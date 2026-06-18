"""
Odds API arbitrage strategy.
Compare implied probability from the-odds-api.com vs Kalshi YES price.
Trade when discrepancy > 5% (after ~2% fees).
"""
import json
import requests
from typing import Optional
from ..config import cfg
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner


ODDS_SPORTS_MAP = {
    "football_nfl": "NFL",
    "basketball_nba": "NBA",
    "baseball_mlb": "MLB",
    "hockey_nhl": "NHL",
    "soccer_epl": "EPL",
}


class OddsArbStrategy:
    name = "odds_arb"
    market_type = "economy"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "min_edge_pct": 0.05,      # 5% edge after fees
            "max_hold_minutes": 60,
            "entry_size_pct": 0.1,
            "fee_buffer": 0.02,         # 2% fee buffer
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        # Try to get odds from external API for sports markets
        sports_df = df[df["market_type"] == "sports"]
        if sports_df.empty:
            return signals

        external_odds = self._fetch_external_odds()
        if not external_odds:
            return signals

        for _, row in sports_df.iterrows():
            try:
                sig = self._check_market(row, external_odds)
                if sig:
                    signals.append(sig)
            except Exception as e:
                print(f"  ⚠️  Odds arb error for {row['market_id']}: {e}")
        return signals

    def _fetch_external_odds(self) -> dict:
        """Fetch current odds from the-odds-api.com. Returns {sport_key: {team: odds}}."""
        if not cfg.ODDS_API_KEY:
            return {}
        try:
            url = f"{cfg.ODDS_API_BASE}/sports/{list(ODDS_SPORTS_MAP.keys())[0]}/odds"
            params = {
                "apiKey": cfg.ODDS_API_KEY,
                "regions": "us",
                "markets": "h2h",  # head-to-head
                "oddsFormat": "decimal",
            }
            r = requests.get(url, params=params, timeout=10)
            if r.status_code != 200:
                return {}
            data = r.json()
            odds = {}
            for event in data:
                bm = (event.get("bookmakers") or [{}])[0]
                outcomes = (bm.get("markets") or [{}])[0].get("outcomes") or []
                for outcome in outcomes:
                    team = outcome.get("name", "").lower()
                    price = outcome.get("price")
                    if team and price:
                        odds[team] = price
            return odds
        except Exception as e:
            print(f"  ⚠️  Odds API fetch error: {e}")
            return {}

    def _check_market(self, row, external_odds: dict) -> Optional[dict]:
        """Check if Kalshi price diverges from external odds."""
        question = row["question"].lower()
        kalshi_price = (row["yes_bid"] + row["yes_ask"]) / 2

        # Find matching team in external odds
        implied_prob = None
        for team, odds in external_odds.items():
            if team in question:
                implied_prob = 1.0 / odds  # decimal odds → probability
                break

        if implied_prob is None or implied_prob <= 0 or implied_prob >= 1:
            return None

        kalshi_prob = kalshi_price
        edge = implied_prob - kalshi_prob

        fee_buffer = self.params["fee_buffer"]
        if edge > (self.params["min_edge_pct"] + fee_buffer):
            direction = "yes"
            return {
                "strategy": self.name,
                "market_id": row["market_id"],
                "question": row["question"],
                "side": direction,
                "entry_price": kalshi_price,
                "quantity": 10,
                "reason": f"Edge {edge:.2%} (kalshi {kalshi_prob:.2%} vs implied {implied_prob:.2%})",
                "params": json.dumps(self.params),
            }
        elif edge < -(self.params["min_edge_pct"] + fee_buffer):
            direction = "no"
            return {
                "strategy": self.name,
                "market_id": row["market_id"],
                "question": row["question"],
                "side": direction,
                "entry_price": kalshi_price,
                "quantity": 10,
                "reason": f"Edge {edge:.2%} (kalshi {kalshi_prob:.2%} vs implied {implied_prob:.2%})",
                "params": json.dumps(self.params),
            }
        return None