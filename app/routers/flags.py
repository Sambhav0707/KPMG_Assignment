from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Dict, Any
from app.db import get_db

router = APIRouter(prefix="/flags", tags=["Flags"])

@router.get("", response_model=List[Dict[str, Any]])
def get_flagged_accounts(db: Session = Depends(get_db)):
    """
    Returns a ranked list of flagged customers, sorted by suspicion score descending.
    """
    query = text("""
        SELECT customer_id, suspicion_score AS score, top_reasons, total_qty AS units
        FROM customer_features
        WHERE is_flagged = TRUE
        ORDER BY suspicion_score DESC;
    """)
    result = db.execute(query).fetchall()
    
    flagged = []
    for r in result:
        flagged.append({
            "customer_id": r.customer_id,
            "score": float(r.score) if r.score is not None else 0.0,
            "top_reasons": r.top_reasons,
            "units": int(r.units) if r.units is not None else 0
        })
    return flagged

@router.get("/{customer_id}", response_model=Dict[str, Any])
def get_customer_details(customer_id: str, db: Session = Depends(get_db)):
    """
    Returns the full feature breakdown (raw values) for a specific customer.
    """
    query = text("""
        SELECT *
        FROM customer_features
        WHERE customer_id = :customer_id;
    """)
    result = db.execute(query, {"customer_id": customer_id}).fetchone()
    
    if not result:
        raise HTTPException(status_code=404, detail=f"Customer '{customer_id}' not found.")
    
    # Convert Row mapping to dictionary
    return {
        "customer_id": result.customer_id,
        "total_qty": int(result.total_qty) if result.total_qty is not None else 0,
        "total_orders": int(result.total_orders) if result.total_orders is not None else 0,
        "avg_qty_per_order": float(result.avg_qty_per_order) if result.avg_qty_per_order is not None else 0.0,
        "pct_orders_under_10min": float(result.pct_orders_under_10min) if result.pct_orders_under_10min is not None else 0.0,
        "median_restock_latency_min": float(result.median_restock_latency_min) if result.median_restock_latency_min is not None else 0.0,
        "hype_sku_share": float(result.hype_sku_share) if result.hype_sku_share is not None else 0.0,
        "distinct_skus": int(result.distinct_skus) if result.distinct_skus is not None else 0,
        "distinct_channels": int(result.distinct_channels) if result.distinct_channels is not None else 0,
        "distinct_stores": int(result.distinct_stores) if result.distinct_stores is not None else 0,
        "active_days": int(result.active_days) if result.active_days is not None else 0,
        "credibility_discount": float(result.credibility_discount) if result.credibility_discount is not None else 0.0,
        "suspicion_score": float(result.suspicion_score) if result.suspicion_score is not None else 0.0,
        "is_flagged": bool(result.is_flagged),
        "top_reasons": result.top_reasons
    }
