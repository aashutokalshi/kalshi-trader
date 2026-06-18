"""
Backtest data fetcher — runs every 5 minutes.
Stores raw market data to JSONL files organized by market_id/date.
Data is used for future strategy backtesting.

File structure:
  ~/.kalshi-trader/backtest_data/
    {market_id}/
      {YYYY-MM-DD}.jsonl   ← one JSON object per line, per tick

Each JSONL record:
  {"ts": "2026-06-18T01:45:00Z", "ticker": "...", "title": "...", "yes_bid": 0.45,
   "yes_ask": 0.47, "no_bid": 0.53, "no_ask": 0.55, "volume_fp": 1234.5,
   "liquidity_dollars": 5678.9, "status": "active", "close_time": "...",
   "expected_expiration_time": "..."}
"""
import sys, os, json
from pathlib import Path
from datetime import datetime, date

sys.path.insert(0, '/root/.kalshi-trader')
os.chdir('/root/.kalshi-trader')


DATA_DIR = Path.home() / ".kalshi-trader" / "backtest_data"


def fetch_and_store():
    from src.kalshi_client import KalshiClient
    from src.config import cfg

    kc = KalshiClient()
    markets = kc.get_all_markets()
    now = datetime.utcnow()
    today = now.strftime("%Y-%m-%d")
    ts = now.isoformat() + "Z"

    count = 0
    errors = 0

    for m in markets:
        ticker = m.get("ticker")
        if not ticker:
            continue
        try:
            market_dir = DATA_DIR / ticker
            out_file = market_dir / f"{today}.jsonl"
            market_dir.mkdir(parents=True, exist_ok=True)

            record = {
                "ts": ts,
                "ticker": ticker,
                "title": m.get("title", ""),
                "yes_bid": m.get("yes_bid_dollars"),
                "yes_ask": m.get("yes_ask_dollars"),
                "no_bid": m.get("no_bid_dollars"),
                "no_ask": m.get("no_ask_dollars"),
                "volume_fp": m.get("volume_fp"),
                "liquidity_dollars": m.get("liquidity_dollars"),
                "status": m.get("status"),
                "close_time": m.get("close_time"),
                "expected_expiration_time": m.get("expected_expiration_time"),
                "event_ticker": m.get("event_ticker"),
                # Settlement data (if market has resolved)
                "settlement_price": m.get("result") or m.get("settlement_price"),
            }

            with open(out_file, "a") as f:
                f.write(json.dumps(record) + "\n")

            count += 1
        except Exception as e:
            errors += 1

    total_files = sum(1 for _ in DATA_DIR.rglob("*.jsonl")) if DATA_DIR.exists() else 0
    print(f"  [{ts}] Fetched {count} markets, {errors} errors | "
          f"Total JSONL files: {total_files} | Data dir: {DATA_DIR}")

    return count


if __name__ == "__main__":
    print(f"Backtest data fetcher started at {datetime.utcnow().isoformat()}")
    n = fetch_and_store()
    print(f"Done — {n} market records written")