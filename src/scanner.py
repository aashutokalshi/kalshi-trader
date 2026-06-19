"""
Market scanner — finds and categorizes tradeable Kalshi markets.
Enhanced with orderbook, liquidity, parallel fetching, and time buckets.
"""

import concurrent.futures
from datetime import datetime, timedelta
from typing import Optional
import pandas as pd
from .kalshi_client import KalshiClient

MARKET_TYPE_KEYWORDS = {
    "weather": ["weather", "rain", "snow", "temperature", "hurricane", "storm", "flood", "tornado", "forecast"],
    "sports":  ["game", "win", "championship", "playoff", "super bowl", "world series", "nba", "nfl", "mlb", "nhl", "score", "quarter", "half", "matchup"],
    "politics": ["election", "president", "congress", "senate", "vote", "poll", "primary"],
    "economy": ["gdp", "inflation", "cpi", "fed", "rate", "unemployment", "recession", "fomc", "jobs"],
    "crypto":  ["bitcoin", "btc", "ethereum", "eth", "crypto"],
    "entertainment": ["oscar", "grammy", "emmy", "award", "box office"],
}

SETTLEMENT_WINDOW_DAYS = 45
MIN_VOLUME = 0
MAX_SPREAD = 0.30
MIN_LIQUIDITY = 500
MIN_RECENT_SNAPSHOTS = 3


class MarketScanner:
    def __init__(self, client: Optional[KalshiClient] = None):
        self.client = client or KalshiClient()

    def _enrich_with_orderbook_parallel(self, rows, max_workers=4):
        """Fetch orderbook data in parallel."""
        if not rows:
            return rows

        def fetch_price(row):
            try:
                price = self.client.get_market_price(row["market_id"])
                if price["yes_bid"] > 0 or price["yes_ask"] > 0:
                    row["yes_bid"] = price["yes_bid"]
                    row["yes_ask"] = price["yes_ask"]
                    row["spread"] = price["spread"]
                    row["last_updated"] = "now()"
            except:
                pass
            return row

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            return list(executor.map(fetch_price, rows))

    def _add_time_buckets(self, df):
        """Add time-to-settlement buckets."""
        if df.empty:
            return df
        df = df.copy()
        df["days_to_settle"] = df["days_to_settle"].fillna(999)
        df["time_bucket"] = pd.cut(
            df["days_to_settle"],
            bins=[0, 1, 3, 7, 15, 30, 999],
            labels=["0-1d", "1-3d", "3-7d", "7-15d", "15-30d", "30d+"]
        )
        return df

    def get_all_tradeable(self, enrich_with_orderbook: bool = True) -> pd.DataFrame:
        """Return DataFrame of active markets with real prices and filters."""
        raw = self.client.get_all_markets()
        rows = []
        for m in raw:
            row = self._parse_market(m)
            if row.get("status") != "open":
                continue
            rows.append(row)

        if enrich_with_orderbook and rows:
            rows = self._enrich_with_orderbook_parallel(rows)

        df = pd.DataFrame(rows)
        if df.empty:
            return df

        # Filters
        df = df[df["liquidity"] >= MIN_LIQUIDITY]
        df = df[df["spread"] <= MAX_SPREAD]
        df = df[df["volume"] >= MIN_VOLUME]

        # Time to settlement
        now = pd.Timestamp.now(tz="UTC")
        settlement_dt = pd.to_datetime(df["settlement_date"], utc=True, errors="coerce")
        df["days_to_settle"] = (settlement_dt - now).dt.days
        df = df[df["days_to_settle"].between(0, SETTLEMENT_WINDOW_DAYS)]

        return df

    def _parse_market(self, m: dict) -> dict:
        yes_bid = float(m.get("yes_bid_dollars", 0) or 0)
        yes_ask = float(m.get("yes_ask_dollars", 0) or 0)
        spread = max(0.0, yes_ask - yes_bid)
        return {
            "market_id": m.get("ticker", ""),
            "question": m.get("title", ""),
            "yes_bid": yes_bid,
            "yes_ask": yes_ask,
            "volume": float(m.get("volume_fp", 0) or 0),
            "liquidity": float(m.get("liquidity_dollars", 0) or 0),
            "spread": spread,
            "status": m.get("status", ""),
            "market_type": self._categorize(m.get("title", "")),
            "settlement_date": m.get("expected_expiration_time", m.get("expiration_time", "")),
            "close_time": m.get("close_time", ""),
        }

    def _categorize(self, question: str) -> str:
        q = question.lower()
        for cat, keywords in MARKET_TYPE_KEYWORDS.items():
            if any(kw in q for kw in keywords):
                return cat
        return "other"

    def get_markets_by_type(self, market_type: str) -> pd.DataFrame:
        df = self.get_all_tradeable()
        if df.empty:
            return df
        return df[df["market_type"] == market_type]

    def snapshot_all_markets(self) -> int:
        """Store current prices for active markets with time buckets."""
        df = self.get_all_tradeable(enrich_with_orderbook=True)
        if df.empty:
            return 0

        df = self._add_time_buckets(df)

        from .db import get_supabase
        supabase = get_supabase()
        records = df[["market_id", "yes_bid", "yes_ask", "volume", "spread", "time_bucket"]].to_dict("records")
        for r in records:
            r["snapshot_at"] = "now()"

        try:
            result = supabase.table("market_snapshots").insert(records).execute()
            return len(result.data) if result.data else len(records)
        except Exception as e:
            print(f"  ⚠️  Failed to snapshot markets: {e}")
            return 0
