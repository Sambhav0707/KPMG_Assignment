# Restock Command Center

An enterprise TCG (Trading Card Game) inventory audit panel and reseller detection suite for Indigo League Distribution Co. This system processes high-frequency stock and sales event logs, isolates bot/scalper purchase spikes, recovers genuine collector demand under stockouts, and generates factually verified AI briefing materials.

---

## 🛠️ Step-by-Step Setup Guide

Follow this exact sequence to set up and run the project on a clean machine:

### 1. Clone the Repository
```bash
git clone <repository_url> restock-command-center
cd restock-command-center
```

### 2. Create and Activate Virtual Environment
```bash
# Create virtual env
python -m venv venv

# Activate on Windows (PowerShell)
.\venv\Scripts\Activate.ps1

# Activate on macOS/Linux
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env` and configure your database credentials and Gemini API key:
```bash
cp .env.example .env
```
Inside `.env`:
```ini
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/pokestock
GEMINI_API_KEY=AIzaSy... (your Google Gemini API key)
```

### 5. Initialize Schema & Seed Data
Ensure local PostgreSQL is running and the database specified in your URL (e.g. `pokestock`) is created. Then run the seed script to create tables and load the dataset:
```bash
python db/seed.py
```
*Expected Output:* `Ingestion complete. Total row count in 'events' table: 22420`

### 6. Run Pre-computations (Objectives 1 & 2)
Generate suspicion reseller flags first, then run the corrected demand calculations:
```bash
# Calculate customer features and flag resellers
python -m app.objective1_flags

# Estimate corrected true demand using reseller-filtered sales and stockout gap hours
python -m app.objective2_demand
```

### 7. Run the Application Server
```bash
uvicorn app.main:app --port 8000
```
*Expected Output:* `INFO: Uvicorn running on http://127.0.0.1:8000`

### 8. View the Dashboard
Open your web browser and navigate to:
👉 **[http://localhost:8000/frontend/index.html](http://localhost:8000/frontend/index.html)**

---

## 📂 Repository Directory Layout

```
restock-command-center/
├── README.md               <- Project setup, structure, and developer guide
├── APPROACH.md             <- Design methodology, math formulas, and justifications
├── requirements.txt        <- Python dependencies list
├── .env.example            <- Environment variables template
├── db/
│   ├── schema.sql          <- DDL schemas for events, features, and demand tables
│   └── seed.py             <- Idempotent ingestion script loading events CSV
├── app/
│   ├── main.py             <- FastAPI main entrypoint and static mount configuration
│   ├── db.py               <- Database connection pooling (pool_size=10, max_overflow=15)
│   ├── objective1_flags.py  <- Reseller latency scoring and flagging pre-computations
│   ├── objective2_demand.py <- Stockout censored shortfall demand pre-computations
│   └── routers/
│       ├── flags.py        <- REST API for flagged reseller accounts and metrics
│       ├── demand.py       <- REST API for corrected demand estimates
│       ├── kpis.py         <- REST API serving the 5 aggregated inventory KPIs
│       └── briefing.py     <- REST API for grounded compliance and restock briefings
├── data/
│   └── pokestock_events.csv <- Raw TCG event logs (sales, returns, restocks)
└── frontend/
    └── index.html          <- Single-page vanilla HTML/CSS/JS dashboard panel
```

---

## 🔄 Ingestion & Application Flow

1. **Idempotent Ingestion**: [seed.py](file:///e:/FastAPI%20Projects/Sambhav%20Dalal/db/seed.py) drops tables, rebuilds them using [schema.sql](file:///e:/FastAPI%20Projects/Sambhav%20Dalal/db/schema.sql), cleans duplicate `event_id` keys, handles NaNs, and runs a bulk SQL insert.
2. **Reseller Isolation**: [objective1_flags.py](file:///e:/FastAPI%20Projects/Sambhav%20Dalal/app/objective1_flags.py) computes restock latency, volume, and concentration metrics, applies percentile rank transformations, discounts normal collector traits, and flags bot accounts.
3. **Censored Shortfall Recovery**: [objective2_demand.py](file:///e:/FastAPI%20Projects/Sambhav%20Dalal/app/objective2_demand.py) subtracts flagged sales to get organic numbers, detects $\ge 4$-hour stockout gaps following sellouts, and adds pre-depletion velocity shortfalls to reconstruct true organic demand.
4. **REST APIs & Performance**: FastAPI routers serve metrics instantly using a tuned pool (`pool_size=10`, `max_overflow=15`, `pool_pre_ping=True`) to handle concurrent traffic.
5. **Vanilla CSS/JS Dashboard**: Renders the 5 KPIs, flagged customer audits, and product demand metrics in a responsive UI. Includes loading skeleton frames and server error fallbacks.

---

## 📝 Key Code Snippets

### 1. Reseller restock latency calculation (`app/objective1_flags.py`)
Matches sale events to the nearest prior restock of the same product at the same store:
```python
sales = df[df['event_type'] == 'sale'].sort_values('timestamp')
restocks = df[df['event_type'] == 'restock'].sort_values('timestamp')

# Merge sale to closest preceding restock by product and store
merged = pd.merge_asof(
    sales,
    restocks,
    on='timestamp',
    by=['product_id', 'store_id'],
    direction='backward',
    suffixes=('', '_restock')
)
merged['latency_min'] = (merged['timestamp'] - merged['timestamp_restock']).dt.total_seconds() / 60.0
```

### 2. Stockout window censored shortfall recovery (`app/objective2_demand.py`)
Computes pre-depletion organic sale velocity and lost demand during out-of-stock periods:
```python
# Measure organic sales in the first hour of a restock window
sales_1h = organic_sales_in_window[
    (organic_sales_in_window['timestamp'] >= r_time) & 
    (organic_sales_in_window['timestamp'] <= r_time + pd.Timedelta(hours=1))
]
hourly_rate = sales_1h['qty'].sum()  # Pre-depletion velocity

# Identify gap to next replenishment
gap_hours = (next_restock_time - last_sale_time).total_seconds() / 3600.0
if gap_hours >= 4.0:
    # Recover censored shortfall, capped at 100 for safety
    shortfall = min(100.0, hourly_rate * gap_hours)
```

### 3. Recursive Regex Grounding Verification (`app/routers/briefing.py`)
Enforces strict factual boundaries on LLM-generated briefing summaries:
```python
def verify_grounding(briefing_text: str, evidence: dict) -> bool:
    # Find all numeric characters in generated text
    numbers = re.findall(r'\b\d+(?:\.\d+)?\b', briefing_text)
    allowed_strings = []
    allowed_numbers = set()
    
    # Recursively unpack structured JSON evidence dictionary
    def extract_grounded_values(data):
        if isinstance(data, dict):
            for v in data.values(): extract_grounded_values(v)
        elif isinstance(data, list):
            for item in data: extract_grounded_values(item)
        elif isinstance(data, (int, float)):
            allowed_numbers.update([data, data * 100.0, round(data), int(data)])
            allowed_strings.append(str(data))
        elif data is not None:
            allowed_strings.append(str(data))
            
    extract_grounded_values(evidence)
    
    for num_str in numbers:
        if any(num_str in s for s in allowed_strings):
            continue
        try:
            num_val = float(num_str)
            if any(abs(num_val - n) < 0.01 for n in allowed_numbers):
                continue
        except ValueError:
            pass
        return False  # Grounding violation found
    return True
```
