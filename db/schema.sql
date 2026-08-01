-- db/schema.sql

CREATE TABLE IF NOT EXISTS events (
  event_id      TEXT PRIMARY KEY,
  event_type    TEXT NOT NULL CHECK (event_type IN ('sale','restock','return')),
  timestamp     TIMESTAMP NOT NULL,
  store_id      TEXT NOT NULL,
  city          TEXT,
  region        TEXT,
  channel       TEXT,
  product_id    TEXT NOT NULL,
  product_name  TEXT,
  qty           INTEGER NOT NULL,
  unit_price    NUMERIC(10,2),
  customer_id   TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_type_time ON events(event_type, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_product_store ON events(product_id, store_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_customer ON events(customer_id);

CREATE TABLE IF NOT EXISTS customer_features (
  customer_id TEXT PRIMARY KEY,
  total_qty INTEGER, total_orders INTEGER,
  avg_qty_per_order NUMERIC, pct_orders_under_10min NUMERIC,
  median_restock_latency_min NUMERIC, hype_sku_share NUMERIC,
  distinct_skus INTEGER, distinct_channels INTEGER, distinct_stores INTEGER,
  active_days INTEGER, credibility_discount NUMERIC,
  suspicion_score NUMERIC, is_flagged BOOLEAN, top_reasons TEXT[]
);

CREATE TABLE IF NOT EXISTS demand_estimates (
  product_id TEXT, store_id TEXT,   -- store_id nullable is represented by sentinel value like 'GLOBAL'
  organic_sales INTEGER, returns INTEGER, censored_shortfall INTEGER,
  corrected_demand INTEGER,
  PRIMARY KEY (product_id, store_id)
);
