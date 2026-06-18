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

# Ensure we use the project venv (/root/.kalshi-trader/venv) for all dependencies (psycopg2-binary, etc.)
if not any(p in sys.executable for p in ['.kalshi-trader/venv', 'kalshi-trader/venv']) or not sys.executable.endswith(('python', 'python3')):
    venv_py = '/root/.kalshi-trader/venv/bin/python3'
    if os.path.exists(venv_py):
        print(f"[FETCH] Re-executing with project venv: {venv_py}")
        os.execv(venv_py, [venv_py] + sys.argv)

sys.path.insert(0, '/root/.kalshi-trader')
os.chdir('/root/.kalshi-trader')


DATA_DIR = Path.home() / ".kalshi-trader" / "backtest_data"


def _float_or_none(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _settlement_price(m: dict):
    v = m.get("settlement_price")
    if v is not None and v != "":
        return _float_or_none(v)
    result = m.get("result")
    if isinstance(result, str):
        r = result.lower()
        if r == "yes":
            return 1.0
        if r == "no":
            return 0.0
    return _float_or_none(result)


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