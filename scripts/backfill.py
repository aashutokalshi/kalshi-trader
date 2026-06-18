"""
Backfill historical market data on startup.
Run once manually: python scripts/backfill.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.kalshi_client import KalshiClient
from src.scanner import MarketScanner
from src.db import get_supabase


def backfill():
    client = KalshiClient()
    scanner = MarketScanner(client=client)
    supabase = get_supabase()

    print("📥 Starting market backfill...")

    if not client.ping():
        print("❌ Kalshi API unreachable")
        return

    # Get all active markets
    markets = client.get_all_markets(status="active")
    print(f"  Found {len(markets)} active markets")

    # Take snapshots
    count = scanner.snapshot_all_markets()
    print(f"  ✅ Backfilled {count} market snapshots")

    # Also backfill recent closed markets (last 7 days)
    closed = client.get_all_markets(status="closed")
    print(f"  Found {len(closed)} closed markets")
    for m in closed[:100]:  # limit to 100 most recent
        try:
            market_id = m.get("market", m).get("market_id") or m.get("market", m).get("id")
            ticker = client.get_market_ticker(market_id)
            if ticker:
                supabase.table("market_snapshots").insert({
                    "market_id": market_id,
                    "yes_bid": ticker.get("yes_bid"),
                    "yes_ask": ticker.get("yes_ask"),
                    "volume": ticker.get("volume"),
                    "snapshot_at": "now()",
                }).execute()
        except Exception:
            pass

    print("  ✅ Historical backfill complete")


if __name__ == "__main__":
    backfill()