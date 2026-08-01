from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text
import google.generativeai as genai
import os
import re
from typing import Dict, Any
from dotenv import load_dotenv
from app.db import get_db

# Load environment variables
load_dotenv()

router = APIRouter(prefix="/ai", tags=["AI"])

def verify_grounding(briefing_text: str, evidence: dict) -> bool:
    """
    Parses the generated briefing text for all numbers (integers and floats) 
    and checks that every number is recursively grounded in the evidence dictionary.
    """
    numbers = re.findall(r'\b\d+(?:\.\d+)?\b', briefing_text)
    
    allowed_strings = []
    allowed_numbers = set()
    
    def extract_grounded_values(data):
        if isinstance(data, dict):
            for v in data.values():
                extract_grounded_values(v)
        elif isinstance(data, list):
            for item in data:
                extract_grounded_values(item)
        elif isinstance(data, (int, float)):
            allowed_numbers.add(data)
            allowed_numbers.add(data * 100.0)
            allowed_numbers.add(round(data))
            allowed_numbers.add(int(data))
            allowed_strings.append(str(data))
        elif data is not None:
            allowed_strings.append(str(data))
            
    extract_grounded_values(evidence)
    
    for num_str in numbers:
        in_string = any(num_str in s for s in allowed_strings)
        if in_string:
            continue
            
        try:
            num_val = float(num_str)
            is_numeric_match = any(abs(num_val - n) < 0.01 for n in allowed_numbers)
            if is_numeric_match:
                continue
        except ValueError:
            pass
            
        print(f"Grounding violation: Number '{num_str}' is not grounded in the evidence dict.")
        return False
        
    return True

def get_fallback_briefing(evidence: dict) -> str:
    """
    Renders a standard, pre-templated compliance note using values directly from the evidence dict.
    Used if LLM output fails verification.
    """
    status_str = "FLAGGED" if evidence["is_flagged"] else "CLEARED"
    timestamps_str = ", ".join(evidence["example_timestamps"])
    
    return f"""COMPLIANCE CASE FILE NOTE — CUSTOMER {evidence['customer_id']}

Status: {status_str}
Suspicion Score: {evidence['suspicion_score']:.3f}

Evidence Summary:
- Total Quantity Purchased: {evidence['total_qty']} units across {evidence['total_orders']} orders.
- Average units per order: {evidence['avg_qty_per_order']:.2f}.
- Latency proximity: {evidence['pct_orders_under_10min']:.1f}% of orders occurred within 10 minutes of a product restock.
- Median restock latency: {evidence['median_restock_latency_min']:.2f} minutes.
- Hype SKU Concentration: {evidence['hype_sku_share_pct']:.1f}% of units purchased are highly sought-after Crimson/Shadow SKUs.
- Store locations visited: {evidence['distinct_stores']} store(s).
- Active shopping days: {evidence['active_days']} day(s) across {evidence['distinct_channels']} channel(s).
- Credibility Discount applied: {evidence['credibility_discount']:.3f} (In-store purchase share: {evidence['in_store_share_pct']:.1f}%).

Example restock harvesting timestamps:
{timestamps_str if evidence['example_timestamps'] else "None recorded."}

[Verified System Fallback Briefing]
"""

@router.get("/flag-briefing/{customer_id}", response_model=Dict[str, Any])
def get_flag_briefing(customer_id: str, db: Session = Depends(get_db)):
    """
    Generates an AI-powered compliance briefing grounded in customer metrics.
    """
    # 1. Query customer features
    query_features = text("""
        SELECT * FROM customer_features WHERE customer_id = :customer_id;
    """)
    features = db.execute(query_features, {"customer_id": customer_id}).fetchone()
    if not features:
        raise HTTPException(status_code=404, detail=f"Customer '{customer_id}' not found.")
        
    # 2. Query in-store purchase share from events
    query_instore = text("""
        SELECT 
            COALESCE(SUM(qty), 0) as total_qty,
            COALESCE(SUM(CASE WHEN channel = 'in_store' THEN qty ELSE 0 END), 0) as instore_qty
        FROM events
        WHERE event_type = 'sale' AND customer_id = :customer_id;
    """)
    instore = db.execute(query_instore, {"customer_id": customer_id}).fetchone()
    
    total_qty = float(instore.total_qty)
    instore_qty = float(instore.instore_qty)
    in_store_share_pct = (instore_qty / total_qty * 100.0) if total_qty > 0 else 0.0

    # 3. Query up to 3 example timestamps where customer purchased within 10 minutes of a restock
    query_timestamps = text("""
        WITH sales_with_restocks AS (
            SELECT DISTINCT s.timestamp
            FROM events s
            JOIN events r ON r.product_id = s.product_id 
                         AND r.store_id = s.store_id 
                         AND r.event_type = 'restock'
                         AND r.timestamp <= s.timestamp
                         AND s.timestamp - r.timestamp <= INTERVAL '10 minutes'
            WHERE s.event_type = 'sale' AND s.customer_id = :customer_id
        )
        SELECT timestamp FROM sales_with_restocks
        ORDER BY timestamp
        LIMIT 3;
    """)
    timestamps = db.execute(query_timestamps, {"customer_id": customer_id}).fetchall()
    example_timestamps = [str(t.timestamp) for t in timestamps]

    # 4. Build evidence dictionary
    evidence = {
        "customer_id": features.customer_id,
        "suspicion_score": round(float(features.suspicion_score), 3),
        "is_flagged": bool(features.is_flagged),
        "total_qty": int(features.total_qty),
        "total_orders": int(features.total_orders),
        "avg_qty_per_order": round(float(features.avg_qty_per_order), 2),
        "pct_orders_under_10min": round(float(features.pct_orders_under_10min), 2),
        "median_restock_latency_min": round(float(features.median_restock_latency_min), 2),
        "hype_sku_share_pct": round(float(features.hype_sku_share) * 100.0, 2),
        "distinct_skus": int(features.distinct_skus),
        "distinct_stores": int(features.distinct_stores),
        "distinct_channels": int(features.distinct_channels),
        "active_days": int(features.active_days),
        "credibility_discount": round(float(features.credibility_discount), 3),
        "in_store_share_pct": round(in_store_share_pct, 2),
        "example_timestamps": example_timestamps
    }

    # 5. Call Gemini API to generate briefing
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        # Fallback if API key is not configured in env
        briefing_text = get_fallback_briefing(evidence)
        return {"briefing": briefing_text, "evidence": evidence}
        
    try:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel('gemini-1.5-flash')
        
        system_prompt = (
            "You are writing a compliance case-file note for a TCG retail store manager.\n"
            "Use ONLY the numbers and facts provided in the evidence dictionary below.\n"
            "Do not introduce any figure, percentage, timeline, date, or claim not explicitly present in the dict.\n"
            "Keep the note professional, concise, objective, and well-structured."
        )
        
        user_message = f"Evidence dictionary:\n{evidence}"
        
        # Combine instructions and data
        full_prompt = f"{system_prompt}\n\n{user_message}"
        
        response = model.generate_content(full_prompt)
        briefing_text = response.text
        
        # 6. Verify grounding via Regex
        if not verify_grounding(briefing_text, evidence):
            print("Grounding check failed. Falling back to pre-templated note.")
            briefing_text = get_fallback_briefing(evidence)
            
    except Exception as e:
        print(f"Error calling LLM provider: {e}. Falling back to pre-templated note.")
        briefing_text = get_fallback_briefing(evidence)
        
    return {
        "briefing": briefing_text,
        "evidence": evidence
    }

def get_fallback_advisory(evidence: dict) -> str:
    """
    Renders a standard, pre-templated restock advisory note using values directly from the evidence dict.
    Used if LLM output fails verification.
    """
    lines = [
        f"RESTOCK ADVISORY REPORT — PRODUCT {evidence['product_id']}",
        "",
        "Global Summary Stats:",
        f"- Organic Sales: {evidence['global_organic_sales']} units",
        f"- Returns: {evidence['global_returns']} units",
        f"- Estimated Shortfall: {evidence['global_shortfall']} units",
        f"- Corrected True Demand: {evidence['global_corrected_demand']} units",
        ""
    ]
    
    under_served = []
    for store in evidence["store_estimates"]:
        if store["censored_shortfall"] > 0:
            under_served.append(store)
            
    if under_served:
        lines.append("Store-level Recommendations (Under-served Locations):")
        for store in under_served:
            lines.append(
                f"- Store {store['store_id']}: Shortfall of {store['censored_shortfall']} units "
                f"({store['shortfall_pct']:.1f}% of corrected demand: {store['corrected_demand']} units)."
            )
    else:
        lines.append("Store-level Recommendations: No store-level critical stockouts or shortages detected.")
        
    lines.append("\n[Verified System Fallback Advisory]")
    return "\n".join(lines)

@router.get("/restock-advisory/{product_id}", response_model=Dict[str, Any])
def get_restock_advisory(product_id: str, db: Session = Depends(get_db)):
    """
    Generates a restock advisory case note recommending which stores are under-served relative to corrected demand.
    """
    query = text("""
        SELECT store_id, organic_sales, returns, censored_shortfall, corrected_demand
        FROM demand_estimates
        WHERE product_id = :product_id;
    """)
    rows = db.execute(query, {"product_id": product_id}).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail=f"Product '{product_id}' demand estimates not found.")
        
    global_row = None
    store_estimates = []
    
    for r in rows:
        if r.store_id == "GLOBAL":
            global_row = r
        else:
            organic = int(r.organic_sales)
            shortfall = int(r.censored_shortfall)
            demand = int(r.corrected_demand)
            pct = (shortfall / demand * 100.0) if demand > 0 else 0.0
            
            store_estimates.append({
                "store_id": r.store_id,
                "organic_sales": organic,
                "returns": int(r.returns),
                "censored_shortfall": shortfall,
                "corrected_demand": demand,
                "shortfall_pct": round(pct, 2)
            })
            
    if not global_row:
        # Fallback to the first row if global row is missing
        global_row = rows[0]
        
    evidence = {
        "product_id": product_id,
        "global_organic_sales": int(global_row.organic_sales),
        "global_returns": int(global_row.returns),
        "global_shortfall": int(global_row.censored_shortfall),
        "global_corrected_demand": int(global_row.corrected_demand),
        "store_estimates": store_estimates
    }
    
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        advisory_text = get_fallback_advisory(evidence)
        return {"advisory": advisory_text, "evidence": evidence}
        
    try:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel('gemini-1.5-flash')
        
        system_prompt = (
            "You are writing a restock advisory report for a trading card product.\n"
            "Use ONLY the numbers and facts provided in the evidence dictionary below.\n"
            "Do not introduce any figure, percentage, or store name not present in it.\n"
            "Be concise, and recommend which stores are under-served (have shortfalls) relative to corrected demand."
        )
        
        user_message = f"Evidence dictionary:\n{evidence}"
        full_prompt = f"{system_prompt}\n\n{user_message}"
        
        response = model.generate_content(full_prompt)
        advisory_text = response.text
        
        if not verify_grounding(advisory_text, evidence):
            print("Grounding check failed on restock advisory. Falling back to pre-templated note.")
            advisory_text = get_fallback_advisory(evidence)
            
    except Exception as e:
        print(f"Error calling LLM for restock advisory: {e}. Falling back to pre-templated note.")
        advisory_text = get_fallback_advisory(evidence)
        
    return {
        "advisory": advisory_text,
        "evidence": evidence
    }
