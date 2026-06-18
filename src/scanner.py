"""
Market scanner — finds and categorizes tradeable Kalshi markets.
"""
import time
import math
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
MIN_VOLUME = 0       # relaxed to 0 for demo/paper-trading (volumes max ~9 in current test env; aggressive to generate signals)
MAX_SPREAD = 0.45     # allow very wide markets; early-exit manager and fee-aware strategies decide whether edge is worth it


class MarketScanner:
    def __init__(self, client: Optional[KalshiClient] = None):
        self.client = client or KalshiClient()

    def get_all_tradeable(self) -> pd.DataFrame:
        """Return DataFrame of all active markets passing filters."""
        raw = self.client.get_all_markets()
        rows = []
        for m in raw:
            rows.append(self._parse_market(m))
        df = pd.DataFrame(rows)
        if df.empty:
            return df

        # Filter: settlement within 15 days
        now = pd.Timestamp.now(tz="UTC")
        settlement_dt = pd.to_datetime(df["settlement_date"], utc=True, errors="coerce")
        df["days_to_settle"] = (settlement_dt - now).dt.days
        df = df[df["days_to_settle"].between(0, SETTLEMENT_WINDOW_DAYS)]

        # Filter: spread < 15 cents
        df = df[df["spread"] <= MAX_SPREAD]

        # Filter: volume > $10k (estimated)
        df = df[df["volume"] >= MIN_VOLUME]

        return df

    def _parse_market(self, m: dict) -> dict:
        # Demo API fields: yes_bid_dollars, yes_ask_dollars, volume_fp, ticker, title, status
        yes_bid = float(m.get("yes_bid_dollars", 0) or 0)
        yes_ask = float(m.get("yes_ask_dollars", 0) or 0)
        spread = max(0.0, yes_ask - yes_bid)
        return {
            "market_id":    m.get("ticker", ""),
            "question":     m.get("title", ""),
            "yes_bid":      yes_bid,
            "yes_ask":      yes_ask,
            "volume":       float(m.get("volume_fp", 0) or 0),
            "liquidity":    float(m.get("liquidity_dollars", 0) or 0),
            "spread":       spread,
            "status":       m.get("status", ""),
            "market_type":  self._categorize(m.get("title", "")),
            "settlement_date": m.get("expected_expiration_time", m.get("expiration_time", "")),
            "close_time":   m.get("close_time", ""),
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
        """Store current prices for all tradeable markets in Supabase."""
        df = self.get_all_tradeable()
        if df.empty:
            return 0
        from .db import get_supabase
        supabase = get_supabase()
        records = df[["market_id", "yes_bid", "yes_ask", "volume", "spread"]].to_dict("records")
        for r in records:
            r["snapshot_at"] = "now()"
        try:
            result = supabase.table("market_snapshots").insert(records).execute()
            return len(result.data) if result.data else len(records)
        except Exception as e:
            print(f"  ⚠️  Failed to snapshot markets: {e}")
            return 0