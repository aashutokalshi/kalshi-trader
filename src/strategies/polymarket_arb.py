"""
Polymarket cross-venue arbitrage.
Compare equivalent markets on Polymarket vs Kalshi.
Trade when price diverges by > 3 cents.
"""
import json
import requests
from typing import Optional
from ..config import cfg
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner


class PolymarketArbStrategy:
    name = "polymarket_arb"
    market_type = "economy"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "min_divergence": 0.03,     # 3 cents
            "max_hold_minutes": 120,
            "entry_size_pct": 0.1,
        }
        self._polymarket_prices: dict = {}

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        # Fetch Polymarket prices
        pm_prices = self._fetch_polymarket_prices()
        if not pm_prices:
            return signals

        for _, row in df.iterrows():
            try:
                sig = self._check_market(row, pm_prices)
                if sig:
                    signals.append(sig)
            except Exception as e:
                print(f"  ⚠️  Polymarket arb error for {row['market_id']}: {e}")
        return signals

    def _fetch_polymarket_prices(self) -> dict:
        """Fetch top Polymarket markets and their prices."""
        try:
            url = "https://clob.polymarket.com/markets"
            headers = {"Accept": "application/json"}
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200:
                return {}
            data = r.json()
            prices = {}
            for m in data.get("markets", []):
                question = m.get("question", "").lower()
                for outcome in m.get("outcomes", []):
                    prices[question] = float(outcome.get("price", 0))
            return prices
        except Exception as e:
            print(f"  ⚠️  Polymarket fetch error: {e}")
            return {}

    def _check_market(self, row, pm_prices: dict) -> Optional[dict]:
        """Check if Kalshi vs Polymarket price diverges."""
        kalshi_price = (row["yes_bid"] + row["yes_ask"]) / 2
        question = row["question"].lower()

        # Find matching Polymarket market
        pm_price = None
        for pm_q, price in pm_prices.items():
            if any(word in question for word in pm_q.split() if len(word) > 4):
                pm_price = price
                break

        if pm_price is None or pm_price <= 0 or pm_price >= 1:
            return None

        divergence = kalshi_price - pm_price

        if abs(divergence) < self.params["min_divergence"]:
            return None

        direction = "yes" if divergence < 0 else "no"
        return {
            "strategy": self.name,
            "market_id": row["market_id"],
            "question": row["question"],
            "side": direction,
            "entry_price": kalshi_price,
            "quantity": 10,
            "reason": f"Poly {pm_price:.3f} vs Kalshi {kalshi_price:.3f}, div {divergence:.3f}",
            "params": json.dumps(self.params),
        }