from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Dict, Any
from app.db import get_db

router = APIRouter(prefix="/kpi", tags=["KPIs"])

@router.get("/fulfillment-rate", response_model=Dict[str, Any])
def get_fulfillment_rate(db: Session = Depends(get_db)):
    """
    Genuine Demand Fulfillment Rate: organic_sales / corrected_demand * 100
    """
    query = text("""
        SELECT 
            COALESCE(SUM(organic_sales), 0) as organic,
            COALESCE(SUM(corrected_demand), 0) as demand
        FROM demand_estimates
        WHERE store_id = 'GLOBAL';
    """)
    result = db.execute(query).fetchone()
    
    organic = float(result.organic)
    demand = float(result.demand)
    
    if demand > 0:
        val = (organic / demand) * 100.0
    else:
        val = 100.0
        
    val = round(val, 1)
    
    # Status thresholds: ok >= 80, warn >= 60, bad < 60
    if val >= 80.0:
        status = "ok"
    elif val >= 60.0:
        status = "warn"
    else:
        status = "bad"
        
    return {
        "value": f"{val}%",
        "status": status,
        "context": "Ratio of organic collector sales to corrected true demand (estimated uncensored shortfall + organic sales)."
    }

@router.get("/stockout-days", response_model=Dict[str, Any])
def get_stockout_days(db: Session = Depends(get_db)):
    """
    Stockout Days: Count of restock windows where a zero-sales gap of 4+ hours occurred.
    """
    # Count gaps using SQL window function LEAD
    query = text("""
        WITH ordered_events AS (
            SELECT 
                product_id,
                store_id,
                event_type, 
                timestamp,
                LEAD(event_type) OVER (PARTITION BY product_id, store_id ORDER BY timestamp) as next_event_type,
                LEAD(timestamp) OVER (PARTITION BY product_id, store_id ORDER BY timestamp) as next_timestamp
            FROM events
        )
        SELECT COALESCE(COUNT(*), 0) as gap_count
        FROM ordered_events
        WHERE (
            (event_type = 'sale' AND next_event_type = 'restock')
            OR (event_type = 'restock' AND next_event_type = 'restock')
            OR (next_event_type IS NULL AND event_type = 'sale')
          )
          AND COALESCE(next_timestamp, (SELECT MAX(timestamp) FROM events)) - timestamp >= INTERVAL '4 hours';
    """)
    result = db.execute(query).fetchone()
    gap_count = int(result.gap_count)
    
    # Status thresholds: ok <= 100, warn <= 300, bad > 300
    if gap_count <= 100:
        status = "ok"
    elif gap_count <= 300:
        status = "warn"
    else:
        status = "bad"
        
    return {
        "value": str(gap_count),
        "status": status,
        "context": f"Total of {gap_count} critical out-of-stock periods (sales gaps of 4+ hours before restock) detected."
    }

@router.get("/reseller-capture-share", response_model=Dict[str, Any])
def get_reseller_capture_share(db: Session = Depends(get_db)):
    """
    % of Units Captured by Flagged Buyers: flagged units / total units sold
    """
    query = text("""
        SELECT 
            (SELECT COALESCE(SUM(total_qty), 0) FROM customer_features WHERE is_flagged = TRUE) as reseller_qty,
            (SELECT COALESCE(SUM(qty), 0) FROM events WHERE event_type = 'sale') as total_qty;
    """)
    result = db.execute(query).fetchone()
    
    reseller_qty = float(result.reseller_qty)
    total_qty = float(result.total_qty)
    
    if total_qty > 0:
        val = (reseller_qty / total_qty) * 100.0
    else:
        val = 0.0
        
    val = round(val, 1)
    
    # Status thresholds: ok < 10%, warn < 25%, bad >= 25%
    if val < 10.0:
        status = "ok"
    elif val < 25.0:
        status = "warn"
    else:
        status = "bad"
        
    return {
        "value": f"{val}%",
        "status": status,
        "context": f"{val}% of all sold units were captured by suspected reseller/bot accounts."
    }

@router.get("/restock-to-sellout-time", response_model=Dict[str, Any])
def get_restock_to_sellout_time(db: Session = Depends(get_db)):
    """
    Median minutes from restock to last sale before a stockout gap (across all windows with 4+ hour gap).
    """
    query = text("""
        WITH restock_windows AS (
            SELECT 
                product_id,
                store_id,
                timestamp as restock_time,
                LEAD(timestamp) OVER (PARTITION BY product_id, store_id ORDER BY timestamp) as next_restock_time
            FROM events
            WHERE event_type = 'restock'
        ),
        sales_in_windows AS (
            SELECT 
                rw.product_id,
                rw.store_id,
                rw.restock_time,
                rw.next_restock_time,
                s.timestamp as sale_time,
                ROW_NUMBER() OVER (PARTITION BY rw.product_id, rw.store_id, rw.restock_time ORDER BY s.timestamp DESC) as rnum
            FROM restock_windows rw
            JOIN events s ON s.product_id = rw.product_id 
                         AND s.store_id = rw.store_id 
                         AND s.event_type = 'sale'
                         AND s.timestamp >= rw.restock_time
                         AND (rw.next_restock_time IS NULL OR s.timestamp < rw.next_restock_time)
        ),
        stockout_windows AS (
            SELECT 
                restock_time,
                sale_time,
                EXTRACT(EPOCH FROM (COALESCE(next_restock_time, (SELECT MAX(timestamp) FROM events)) - sale_time)) / 60.0 as gap_minutes,
                EXTRACT(EPOCH FROM (sale_time - restock_time)) / 60.0 as sellout_minutes
            FROM sales_in_windows
            WHERE rnum = 1
        )
        SELECT COALESCE(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY sellout_minutes), 0) as median_sellout_minutes
        FROM stockout_windows
        WHERE gap_minutes >= 240;
    """)
    result = db.execute(query).fetchone()
    sellout_mins = float(result.median_sellout_minutes)
    
    # Status thresholds: ok >= 120 mins, warn >= 60 mins, bad < 60 mins
    # Faster depletion indicates heavier stock harvesting
    if sellout_mins >= 120.0:
        status = "ok"
    elif sellout_mins >= 60.0:
        status = "warn"
    else:
        status = "bad"
        
    if sellout_mins > 1440.0:
        val_str = f"{round(sellout_mins / 1440.0, 1)} days"
    elif sellout_mins > 60.0:
        val_str = f"{round(sellout_mins / 60.0, 1)} hours"
    else:
        val_str = f"{round(sellout_mins, 1)} minutes"
        
    return {
        "value": val_str,
        "status": status,
        "context": f"Median shelf lifetime before stockout: {round(sellout_mins, 1)} minutes."
    }

@router.get("/reseller-share-trend", response_model=Dict[str, Any])
def get_reseller_share_trend(db: Session = Depends(get_db)):
    """
    7-day rolling % of units sold to flagged reseller accounts.
    """
    query = text("""
        WITH daily_sales AS (
            SELECT 
                DATE(timestamp) as sale_date,
                SUM(qty) as total_qty,
                SUM(CASE WHEN customer_id IN (SELECT customer_id FROM customer_features WHERE is_flagged = TRUE) THEN qty ELSE 0 END) as flagged_qty
            FROM events
            WHERE event_type = 'sale'
            GROUP BY DATE(timestamp)
        ),
        date_series AS (
            SELECT generate_series(
                (SELECT MIN(sale_date) FROM daily_sales),
                (SELECT MAX(sale_date) FROM daily_sales),
                INTERVAL '1 day'
            )::date as sale_date
        ),
        filled_daily_sales AS (
            SELECT 
                ds.sale_date,
                COALESCE(ds_val.total_qty, 0) as total_qty,
                COALESCE(ds_val.flagged_qty, 0) as flagged_qty
            FROM date_series ds
            LEFT JOIN daily_sales ds_val ON ds_val.sale_date = ds.sale_date
        ),
        rolling_sales AS (
            SELECT 
                sale_date,
                SUM(total_qty) OVER (ORDER BY sale_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) as rolling_total_qty,
                SUM(flagged_qty) OVER (ORDER BY sale_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) as rolling_flagged_qty
            FROM filled_daily_sales
        )
        SELECT 
            sale_date,
            CASE WHEN rolling_total_qty > 0 
                 THEN ROUND((rolling_flagged_qty::numeric / rolling_total_qty::numeric) * 100.0, 2)
                 ELSE 0.0 
            END as rolling_pct
        FROM rolling_sales
        ORDER BY sale_date;
    """)
    result = db.execute(query).fetchall()
    
    trend = []
    for r in result:
        trend.append({
            "date": str(r.sale_date),
            "value": float(r.rolling_pct)
        })
        
    return {
        "value": trend,
        "status": "ok",
        "context": "7-day rolling percentage of sales quantity matching flagged bot/reseller purchases."
    }

@router.get("/latest-reseller-share", response_model=Dict[str, Any])
def get_latest_reseller_share(db: Session = Depends(get_db)):
    """
    Latest 7-Day Reseller Share: % of units captured by flagged reseller accounts in the final 7 days of record.
    """
    query = text("""
        WITH dates AS (
            SELECT 
                (SELECT MAX(timestamp) FROM events) as max_ts,
                (SELECT MAX(timestamp) FROM events) - INTERVAL '6 days' as start_ts
        )
        SELECT 
            d.start_ts::date as start_date,
            d.max_ts::date as end_date,
            COALESCE(SUM(qty), 0) as total_qty,
            COALESCE(SUM(CASE WHEN customer_id IN (SELECT customer_id FROM customer_features WHERE is_flagged = TRUE) THEN qty ELSE 0 END), 0) as flagged_qty
        FROM dates d
        LEFT JOIN events e ON e.event_type = 'sale' AND e.timestamp >= d.start_ts AND e.timestamp <= d.max_ts
        GROUP BY d.start_ts, d.max_ts;
    """)
    result = db.execute(query).fetchone()
    if not result:
        return {
            "value": "0.0%",
            "status": "ok",
            "context": "No sales recorded in the final period."
        }
        
    start_date = result.start_date
    end_date = result.end_date
    total_qty = float(result.total_qty)
    flagged_qty = float(result.flagged_qty)
    
    val = (flagged_qty / total_qty * 100.0) if total_qty > 0 else 0.0
    val = round(val, 1)
    
    # Status thresholds: ok < 10%, warn < 20%, bad >= 20%
    if val < 10.0:
        status = "ok"
    elif val < 20.0:
        status = "warn"
    else:
        status = "bad"
        
    return {
        "value": f"{val}%",
        "status": status,
        "context": f"Reseller capture rate in the final 7 days of record ({start_date} to {end_date})."
    }

@router.get("/freshness", response_model=Dict[str, Any])
def get_data_freshness(db: Session = Depends(get_db)):
    """
    Returns data ingestion metadata (min/max date, row count) for footer and header.
    """
    query_max = text("SELECT MAX(timestamp) FROM events;")
    query_min = text("SELECT MIN(timestamp) FROM events;")
    query_count = text("SELECT COUNT(*) FROM events;")
    
    max_ts = db.execute(query_max).scalar()
    min_ts = db.execute(query_min).scalar()
    count = db.execute(query_count).scalar()
    
    return {
        "freshness": max_ts.strftime("%Y-%m-%d") if max_ts else "N/A",
        "start_date": min_ts.strftime("%Y-%m-%d") if min_ts else "N/A",
        "row_count": int(count) if count else 0
    }
