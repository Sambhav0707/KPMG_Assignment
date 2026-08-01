from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Dict, Any, Optional
from app.db import get_db

router = APIRouter(prefix="/demand", tags=["Demand"])

@router.get("", response_model=List[Dict[str, Any]])
def get_all_demand_estimates(db: Session = Depends(get_db)):
    """
    Returns all computed demand estimates (both product-level and store-level).
    """
    query = text("""
        SELECT product_id, store_id, organic_sales, returns, censored_shortfall, corrected_demand
        FROM demand_estimates
        ORDER BY product_id, store_id;
    """)
    result = db.execute(query).fetchall()
    
    estimates = []
    for r in result:
        # Convert store_id sentinel back to None or leave as is?
        # The prompt says: "store_id nullable = product-level row"
        # Since we use 'GLOBAL' to bypass DB PK constraints, let's return None for 'GLOBAL'
        # so that it maps 1-to-1 with "store_id NULL" in the JSON response!
        ret_store_id = None if r.store_id == "GLOBAL" else r.store_id
        
        estimates.append({
            "product_id": r.product_id,
            "store_id": ret_store_id,
            "organic_sales": int(r.organic_sales),
            "returns": int(r.returns),
            "censored_shortfall": int(r.censored_shortfall),
            "corrected_demand": int(r.corrected_demand)
        })
    return estimates

@router.get("/{product_id}", response_model=Dict[str, Any])
def get_product_demand_estimate(
    product_id: str, 
    store_id: str = Query("GLOBAL", description="Store ID, or 'GLOBAL' for total across all stores"),
    db: Session = Depends(get_db)
):
    """
    Returns the demand estimate for a specific product and store.
    If store_id is not specified (or set to 'GLOBAL'), returns the aggregated product-level estimate.
    """
    # If store_id is None, treat it as GLOBAL
    db_store_id = "GLOBAL" if not store_id or store_id.upper() == "NULL" or store_id.upper() == "GLOBAL" else store_id

    query = text("""
        SELECT product_id, store_id, organic_sales, returns, censored_shortfall, corrected_demand
        FROM demand_estimates
        WHERE product_id = :product_id AND store_id = :store_id;
    """)
    result = db.execute(query, {"product_id": product_id, "store_id": db_store_id}).fetchone()
    
    if not result:
        raise HTTPException(status_code=404, detail=f"Demand estimate for product '{product_id}' and store '{db_store_id}' not found.")
        
    ret_store_id = None if result.store_id == "GLOBAL" else result.store_id
    
    return {
        "product_id": result.product_id,
        "store_id": ret_store_id,
        "organic_sales": int(result.organic_sales),
        "returns": int(result.returns),
        "censored_shortfall": int(result.censored_shortfall),
        "corrected_demand": int(result.corrected_demand)
    }
