"""Initialize Supabase DB schema. Run once on first setup."""
import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from src.db import get_postgres_pool


def init_db():
    pool = get_postgres_pool()
    conn = pool.getconn()
    try:
        with open(Path(__file__).parent / "setup_supabase.sql") as f:
            sql = f.read()
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        print("✅ Supabase schema initialized successfully")
        
        # Verify
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, status FROM strategies")
            rows = cur.fetchall()
            print(f"  Strategies: {len(rows)}")
            for r in rows:
                print(f"    [{r[2]}] {r[1]}")
    except Exception as e:
        conn.rollback()
        print(f"❌ Error: {e}")
        raise
    finally:
        pool.putconn(conn)


if __name__ == "__main__":
    init_db()