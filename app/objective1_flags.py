import os
import pandas as pd
import numpy as np
from app.db import engine
import psycopg2

def run_reseller_detection():
    # 1. Connect to PostgreSQL and load events
    print("Loading events from database...")
    df = pd.read_sql("SELECT * FROM events;", con=engine)
    
    if len(df) == 0:
        print("No events found in database. Run db/seed.py first.")
        return

    # 2. Filter into sales and restocks
    sales = df[df['event_type'] == 'sale'].copy()
    restocks = df[df['event_type'] == 'restock'].copy()
    
    print(f"Loaded {len(sales)} sales and {len(restocks)} restocks.")

    # 3. Sort by timestamp for order matching (required for merge_asof)
    sales = sales.sort_values('timestamp')
    restocks = restocks.sort_values('timestamp')

    # Prepare restocks with a renamed timestamp to avoid collisions
    restocks_to_merge = restocks[['timestamp', 'product_id', 'store_id']].copy()
    restocks_to_merge = restocks_to_merge.rename(columns={'timestamp': 'restock_timestamp'})

    # 4. Perform match_asof to find the nearest prior restock for the same store + product
    merged = pd.merge_asof(
        sales,
        restocks_to_merge,
        left_on='timestamp',
        right_on='restock_timestamp',
        by=['product_id', 'store_id'],
        direction='backward'
    )

    # 5. Calculate restock latency in minutes
    merged['latency_min'] = (merged['timestamp'] - merged['restock_timestamp']).dt.total_seconds() / 60.0

    # 6. Define an order as a unique combination of (customer_id, timestamp, store_id)
    merged['order_id'] = merged['customer_id'].astype(str) + "_" + merged['timestamp'].astype(str) + "_" + merged['store_id'].astype(str)

    # Group by customer_id and order_id to find latency per order
    order_df = merged.groupby(['customer_id', 'order_id']).agg(
        order_qty=('qty', 'sum'),
        order_min_latency=('latency_min', 'min')
    ).reset_index()

    # Determine if the order occurred within 10 minutes of a restock
    order_df['is_under_10'] = order_df['order_min_latency'] <= 10.0

    # 7. Compute customer-level raw metrics
    print("Aggregating customer features...")
    # Add flags for hype SKUs (P01, P02, P04) and in-store sales
    merged['hype_qty'] = merged.apply(lambda r: r['qty'] if r['product_id'] in ['P01', 'P02', 'P04'] else 0, axis=1)
    merged['in_store_qty'] = merged.apply(lambda r: r['qty'] if r['channel'] == 'in_store' else 0, axis=1)

    cust_agg = merged.groupby('customer_id').agg(
        total_qty=('qty', 'sum'),
        hype_qty_sum=('hype_qty', 'sum'),
        in_store_qty_sum=('in_store_qty', 'sum'),
        distinct_skus=('product_id', 'nunique'),
        distinct_channels=('channel', 'nunique'),
        distinct_stores=('store_id', 'nunique'),
        active_days=('timestamp', lambda x: x.dt.date.nunique()),
        # Median latency (exclude NaN values)
        median_restock_latency_min=('latency_min', lambda x: x.median())
    ).reset_index()

    # Count of total orders and orders within 10m
    customer_orders = order_df.groupby('customer_id').agg(
        total_orders=('order_id', 'count'),
        orders_under_10min=('is_under_10', 'sum')
    ).reset_index()

    # Combine metrics
    cust_df = pd.merge(cust_agg, customer_orders, on='customer_id')

    # Compute shares and averages
    cust_df['avg_qty_per_order'] = cust_df['total_qty'] / cust_df['total_orders']
    cust_df['pct_orders_under_10min'] = (cust_df['orders_under_10min'] / cust_df['total_orders']) * 100.0
    cust_df['hype_sku_share'] = cust_df['hype_qty_sum'] / cust_df['total_qty']
    cust_df['in_store_share'] = cust_df['in_store_qty_sum'] / cust_df['total_qty']

    # Replace NaN latencies with large sentinel value (represents long latency)
    cust_df['median_restock_latency_min'] = cust_df['median_restock_latency_min'].fillna(999999.0)

    # 8. Compute Percentile Normalizations (0 to 1)
    print("Normalizing features to percentiles...")
    cust_df['p_total_qty'] = cust_df['total_qty'].rank(pct=True)
    cust_df['p_avg_qty'] = cust_df['avg_qty_per_order'].rank(pct=True)
    cust_df['p_pct_under_10'] = cust_df['pct_orders_under_10min'].rank(pct=True)
    cust_df['p_hype_share'] = cust_df['hype_sku_share'].rank(pct=True)
    cust_df['p_distinct_stores'] = cust_df['distinct_stores'].rank(pct=True)
    cust_df['p_distinct_channels'] = cust_df['distinct_channels'].rank(pct=True)

    # Invert latency: smaller latency is more suspicious, so 1.0 - percentile
    cust_df['p_latency'] = 1.0 - cust_df['median_restock_latency_min'].rank(pct=True)

    # Credibility metrics
    cust_df['p_distinct_skus'] = cust_df['distinct_skus'].rank(pct=True)
    cust_df['p_active_days'] = cust_df['active_days'].rank(pct=True)
    cust_df['p_in_store_share'] = cust_df['in_store_share'].rank(pct=True)

    # 9. Compute Weighted Suspicion Score & Credibility Discount
    # Weights sum to 1.0
    cust_df['suspicion_score'] = (
        0.30 * cust_df['p_pct_under_10'] +
        0.30 * cust_df['p_latency'] +
        0.15 * cust_df['p_total_qty'] +
        0.10 * cust_df['p_avg_qty'] +
        0.10 * cust_df['p_hype_share'] +
        0.05 * cust_df['p_distinct_stores']
    )

    cust_df['credibility_discount'] = (
        0.15 * cust_df['p_distinct_skus'] +
        0.15 * cust_df['p_active_days'] +
        0.20 * cust_df['p_in_store_share']
    )

    # Final score clipped between 0.0 and 1.0
    cust_df['final_score'] = (cust_df['suspicion_score'] - cust_df['credibility_discount']).clip(lower=0.0, upper=1.0)

    # 10. Flagging Gate logic
    # Score in top 3% AND at least 2 features in their own 90th percentile
    threshold_score = cust_df['final_score'].quantile(0.97)
    print(f"Top 3% score threshold: {threshold_score:.4f}")

    def check_flagged(row):
        if row['final_score'] < threshold_score:
            return False
        
        susp_features = [
            row['p_total_qty'],
            row['p_avg_qty'],
            row['p_pct_under_10'],
            row['p_latency'],
            row['p_hype_share'],
            row['p_distinct_stores'],
            row['p_distinct_channels']
        ]
        exceed_count = sum(1 for f in susp_features if f >= 0.90)
        return exceed_count >= 2

    cust_df['is_flagged'] = cust_df.apply(check_flagged, axis=1)

    # 11. Generate Reason Texts
    def generate_reasons(row):
        reasons = []
        if row['p_pct_under_10'] >= 0.90 and row['pct_orders_under_10min'] > 0:
            reasons.append(f"High restock capture rate: {row['pct_orders_under_10min']:.1f}% of orders occurred within 10 minutes of a restock.")
        if row['p_latency'] >= 0.90 and row['median_restock_latency_min'] < 1440:
            reasons.append(f"Extremely low restock latency: median restock latency of {row['median_restock_latency_min']:.1f} minutes.")
        if row['p_total_qty'] >= 0.90:
            reasons.append(f"High purchase volume: total units purchased is {row['total_qty']}.")
        if row['p_avg_qty'] >= 0.90:
            reasons.append(f"Large order sizes: average quantity per order is {row['avg_qty_per_order']:.1f} units.")
        if row['p_hype_share'] >= 0.90 and row['hype_sku_share'] > 0:
            reasons.append(f"Concentrated hype buyer: {row['hype_sku_share']*100:.1f}% of purchases are highly sought-after Crimson/Shadow SKUs.")
        if row['p_distinct_stores'] >= 0.90:
            reasons.append(f"Cross-store activity: purchased goods from {row['distinct_stores']} different locations.")
            
        if not reasons:
            reasons.append("High overall suspicion index based on historical transaction profiles.")
        return reasons

    cust_df['top_reasons'] = cust_df.apply(generate_reasons, axis=1)

    # 12. Save results to the database (using psycopg2 bulk execute)
    print("Writing features and flags to 'customer_features' table in database...")
    db_url = os.getenv("DATABASE_URL")
    
    conn = psycopg2.connect(db_url)
    conn.autocommit = True
    cursor = conn.cursor()
    
    print("Truncating customer_features table...")
    cursor.execute("TRUNCATE customer_features;")
    
    insert_query = """
    INSERT INTO customer_features (
        customer_id, total_qty, total_orders, avg_qty_per_order,
        pct_orders_under_10min, median_restock_latency_min, hype_sku_share,
        distinct_skus, distinct_channels, distinct_stores, active_days,
        credibility_discount, suspicion_score, is_flagged, top_reasons
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
    """
    
    rows = []
    for _, row in cust_df.iterrows():
        rows.append((
            row['customer_id'],
            int(row['total_qty']),
            int(row['total_orders']),
            float(row['avg_qty_per_order']),
            float(row['pct_orders_under_10min']),
            float(row['median_restock_latency_min']),
            float(row['hype_sku_share']),
            int(row['distinct_skus']),
            int(row['distinct_channels']),
            int(row['distinct_stores']),
            int(row['active_days']),
            float(row['credibility_discount']),
            float(row['final_score']),
            bool(row['is_flagged']),
            list(row['top_reasons'])
        ))
        
    cursor.executemany(insert_query, rows)
    cursor.close()
    conn.close()
    print("Database writing completed successfully.")

    # 13. Print top 15 flagged customer_ids to sanity check
    flagged_df = cust_df[cust_df['is_flagged']].sort_values('final_score', ascending=False)
    print(f"\nTotal Flagged Customers: {len(flagged_df)}")
    print("\n--- TOP 15 FLAGGED CUSTOMER IDs ---")
    for i, (_, row) in enumerate(flagged_df.head(15).iterrows()):
        print(f"{i+1:2d}. ID: {row['customer_id']} | Score: {row['final_score']:.4f} | Qty: {row['total_qty']} | In-store share: {row['in_store_share']:.1%}")

if __name__ == "__main__":
    run_reseller_detection()
