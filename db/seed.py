import os
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine
import psycopg2

def main():
    # 1. Load configuration from .env
    load_dotenv()
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL is not set in .env")
        return

    print("Connecting to database...")
    # 2. Run schema.sql
    try:
        # Use psycopg2 directly to drop tables and execute schema
        conn = psycopg2.connect(db_url)
        conn.autocommit = True
        cursor = conn.cursor()
        
        print("Dropping existing tables for idempotency...")
        cursor.execute("DROP TABLE IF EXISTS events CASCADE;")
        cursor.execute("DROP TABLE IF EXISTS customer_features CASCADE;")
        cursor.execute("DROP TABLE IF EXISTS demand_estimates CASCADE;")
        
        print("Executing db/schema.sql...")
        schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
        with open(schema_path, "r") as f:
            schema_sql = f.read()
        cursor.execute(schema_sql)
        
        cursor.close()
        conn.close()
        print("Database schema initialized successfully.")
    except Exception as e:
        print(f"Error executing schema: {e}")
        return

    # 3. Load CSV data and bulk insert
    try:
        csv_path = os.path.join(os.path.dirname(__file__), "..", "data", "pokestock_events.csv")
        print(f"Loading data from {csv_path}...")
        df = pd.read_csv(csv_path)
        
        # Data formatting and cleanup
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.where(pd.notnull(df), None)
        
        # De-duplicate event_id by appending suffix to duplicates
        cum_count = df.groupby('event_id').cumcount()
        df['event_id'] = df['event_id'] + cum_count.map(lambda x: f"_{x}" if x > 0 else "")
        
        print("Bulk inserting data into events table...")
        engine = create_engine(db_url)
        df.to_sql("events", con=engine, if_exists="append", index=False, method="multi", chunksize=1000)
        
        # Verify row count
        conn = psycopg2.connect(db_url)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM events;")
        count = cursor.fetchone()[0]
        cursor.close()
        conn.close()
        
        print(f"Ingestion complete. Total row count in 'events' table: {count}")
    except Exception as e:
        print(f"Error during ingestion: {e}")

if __name__ == "__main__":
    main()
