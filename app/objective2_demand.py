import os
import pandas as pd
import numpy as np
from app.db import engine
import psycopg2

def run_demand_estimation():
    # 1. Connect to PostgreSQL and load data
    print("Loading events and flagged accounts from database...")
    df = pd.read_sql("SELECT * FROM events;", con=engine)
    
    if len(df) == 0:
        print("No events found in database. Run db/seed.py first.")
        return

    # Load flagged customer IDs
    flagged_df = pd.read_sql("SELECT customer_id FROM customer_features WHERE is_flagged = TRUE;", con=engine)
    flagged_customers = set(flagged_df['customer_id'].tolist())
    print(f"Loaded {len(flagged_customers)} flagged reseller customers.")

    # 2. Get unique list of products and stores
    products = sorted(df['product_id'].unique())
    stores = sorted(df['store_id'].unique())
    print(f"Found {len(products)} products and {len(stores)} stores.")

    # Ensure timestamps are datetime
    df['timestamp'] = pd.to_datetime(df['timestamp'])
    max_time = df['timestamp'].max()
    print(f"Dataset covers time up to: {max_time}")

    # We will compute results for all combinations first, then compile as needed
    all_results = []

    for product_id in products:
        for store_id in stores:
            # Filter events for this product and store
            prod_store_events = df[(df['product_id'] == product_id) & (df['store_id'] == store_id)]
            
            # Sales and returns
            sales = prod_store_events[prod_store_events['event_type'] == 'sale'].sort_values('timestamp')
            returns = prod_store_events[prod_store_events['event_type'] == 'return']
            restocks = prod_store_events[prod_store_events['event_type'] == 'restock'].sort_values('timestamp')
            
            # Calculate organic sales and returns
            total_sales_qty = sales['qty'].sum()
            reseller_sales_qty = sales[sales['customer_id'].isin(flagged_customers)]['qty'].sum()
            return_qty = returns['qty'].sum()
            
            organic_sales = max(0, total_sales_qty - reseller_sales_qty - return_qty)
            
            # Calculate censored shortfall by analyzing restock windows
            censored_shortfall = 0
            
            if len(restocks) > 0:
                restocks_list = restocks.to_dict('records')
                for i, r in enumerate(restocks_list):
                    t_start = r['timestamp']
                    # End of window is next restock timestamp, or max time in dataset
                    t_end = restocks_list[i+1]['timestamp'] if i < len(restocks_list) - 1 else max_time
                    
                    # Sales within this restock window
                    sales_in_window = sales[(sales['timestamp'] >= t_start) & (sales['timestamp'] < t_end)]
                    
                    # Pre-depletion hourly rate: sales in first hour
                    sales_first_hour = sales_in_window[sales_in_window['timestamp'] <= t_start + pd.Timedelta(hours=1)]
                    pre_depletion_rate = sales_first_hour['qty'].sum()
                    
                    # Last sale timestamp in this restock window
                    if not sales_in_window.empty:
                        t_last = sales_in_window['timestamp'].max()
                    else:
                        t_last = t_start
                        
                    # Calculate gap duration
                    gap_duration = t_end - t_last
                    gap_hours = gap_duration.total_seconds() / 3600.0
                    
                    # If gap is 4+ hours, we estimate the censored shortfall
                    if gap_hours >= 4.0:
                        window_shortfall = pre_depletion_rate * gap_hours
                        # Cap shortfall at a sane maximum (e.g. 100 units per restock window)
                        window_shortfall = min(100.0, window_shortfall)
                        censored_shortfall += window_shortfall
                        
            censored_shortfall = int(np.round(censored_shortfall))
            corrected_demand = organic_sales + censored_shortfall
            
            all_results.append({
                "product_id": product_id,
                "store_id": store_id,
                "organic_sales": int(organic_sales),
                "returns": int(return_qty),
                "censored_shortfall": int(censored_shortfall),
                "corrected_demand": int(corrected_demand)
            })

    # Convert to DataFrame for aggregation
    res_df = pd.DataFrame(all_results)

    # Compile the final rows to write to the database:
    # 1. Product-level summary rows (store_id = 'GLOBAL') for all 12 products
    global_rows = res_df.groupby('product_id').agg(
        organic_sales=('organic_sales', 'sum'),
        returns=('returns', 'sum'),
        censored_shortfall=('censored_shortfall', 'sum')
    ).reset_index()
    
    global_rows['store_id'] = 'GLOBAL'
    global_rows['corrected_demand'] = global_rows['organic_sales'] + global_rows['censored_shortfall']

    # 2. Store-level rows for P01, P02, and P04
    high_demand_products = {'P01', 'P02', 'P04'}
    store_rows = res_df[res_df['product_id'].isin(high_demand_products)].copy()

    # Combine both sets of rows
    final_db_rows = pd.concat([global_rows, store_rows], ignore_index=True)

    # 3. Write results to database (using psycopg2 bulk execute)
    print("Writing true demand estimates to 'demand_estimates' table...")
    db_url = os.getenv("DATABASE_URL")
    
    conn = psycopg2.connect(db_url)
    conn.autocommit = True
    cursor = conn.cursor()
    
    print("Truncating demand_estimates table...")
    cursor.execute("TRUNCATE demand_estimates;")
    
    insert_query = """
    INSERT INTO demand_estimates (
        product_id, store_id, organic_sales, returns, censored_shortfall, corrected_demand
    ) VALUES (%s, %s, %s, %s, %s, %s);
    """
    
    rows = []
    for _, row in final_db_rows.iterrows():
        rows.append((
            row['product_id'],
            row['store_id'],
            int(row['organic_sales']),
            int(row['returns']),
            int(row['censored_shortfall']),
            int(row['corrected_demand'])
        ))
        
    cursor.executemany(insert_query, rows)
    cursor.close()
    conn.close()
    print("Database writing completed successfully.")

    # 4. Print summary table
    print("\n--- DEMAND ESTIMATE SUMMARY (GLOBAL PRODUCTS) ---")
    summary = global_rows.sort_values('product_id')
    for _, row in summary.iterrows():
        print(f"Product: {row['product_id']} | Organic Sales: {row['organic_sales']:5d} | Returns: {row['returns']:3d} | Shortfall: {row['censored_shortfall']:5d} | Corrected Demand: {row['corrected_demand']:5d}")

    print("\n--- DEMAND ESTIMATE SUMMARY (HIGH-DEMAND STORES FOR P01, P02, P04) ---")
    stores_summary = store_rows.sort_values(['product_id', 'store_id'])
    for _, row in stores_summary.head(15).iterrows():
        print(f"Product: {row['product_id']} | Store: {row['store_id']} | Organic: {row['organic_sales']:4d} | Shortfall: {row['censored_shortfall']:4d} | Corrected: {row['corrected_demand']:4d}")
    print("...")

if __name__ == "__main__":
    run_demand_estimation()
