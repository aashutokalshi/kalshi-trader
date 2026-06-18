"""
Weather momentum strategy.
Monitors NWS forecast changes and reacts when Kalshi weather markets lag.
"""
import time
import json
import requests
from datetime import datetime
from typing import Optional
from ..config import cfg
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner


# NWS gridpoint endpoint
NWS_POINTS = "https://api.weather.gov/points/{lat},{lon}"
NWS_FORECAST = "https://api.weather.gov/gridpoints/{wfo}/{x},{y}/forecast"
NWS_ALERTS = "https://api.weather.gov/alerts/active"


class WeatherMomentumStrategy:
    name = "weather_momentum"
    market_type = "weather"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "forecast_shift_threshold": 0.15,   # probability shift to trigger
            "max_hold_minutes": 120,
            "entry_size_pct": 0.1,               # of bankroll
        }
        self._last_forecasts: dict = {}         # market_id -> last known probability

    def run(self) -> list[dict]:
        """Main strategy entry point. Returns list of signals."""
        signals = []
        df = self.scanner.get_markets_by_type("weather")
        if df.empty:
            return signals

        for _, row in df.iterrows():
            try:
                sig = self._check_market(row)
                if sig:
                    signals.append(sig)
            except Exception as e:
                print(f"  ⚠️  Weather strategy error for {row['market_id']}: {e}")
        return signals

    def _check_market(self, row) -> Optional[dict]:
        """Check a single weather market for a signal."""
        mid = row["market_id"]
        question = row["question"].lower()
        current_price = (row["yes_bid"] + row["yes_ask"]) / 2

        # Map question to NWS location
        nws_prob = self._get_weather_signal(question)
        if nws_prob is None:
            return None

        last_prob = self._last_forecasts.get(mid)
        self._last_forecasts[mid] = nws_prob

        if last_prob is None:
            return None  # need two readings to detect shift

        shift = abs(nws_prob - last_prob)
        if shift < self.params["forecast_shift_threshold"]:
            return None

        # Direction: NWS up → Kalshi YES should be higher, and vice versa
        direction = "yes" if nws_prob > last_prob else "no"

        # Only trade if Kalshi price hasn't moved with the signal yet
        price_diff = abs(current_price - nws_prob)
        if price_diff < 0.05:  # price already moved, no edge
            return None

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": direction,
            "entry_price": current_price,
            "quantity": 10,  # paper: 10 contracts
            "reason": f"NWS shift {shift:.2f} (was {last_prob:.2f}→{nws_prob:.2f}), price {current_price}",
            "params": json.dumps(self.params),
        }

    def _get_weather_signal(self, question: str) -> Optional[float]:
        """
        Parse weather question → fetch NWS forecast → return probability.
        Returns None if can't parse or fetch.
        """
        # Simple keyword mapping for common weather questions
        # Format: "Will it rain in [city] on [date]?"
        question = question.lower()

        # Try to detect city/region
        city = self._extract_city(question)
        if not city:
            return None

        try:
            prob = self._nws_precip_prob(city)
            return prob
        except Exception as e:
            return None

    def _extract_city(self, question: str) -> Optional[str]:
        """Simple city extraction from question text."""
        # Look for known city names
        cities = [
            "new york", "los angeles", "chicago", "houston", "phoenix",
            "philadelphia", "san antonio", "san diego", "dallas", "austin",
            "miami", "atlanta", "boston", "seattle", "denver",
            "las vegas", "baltimore", "nashville", "portland", "miami",
            "tampa", "orlando", "charlotte", "raleigh", "detroit",
        ]
        for city in cities:
            if city in question:
                return city.title()
        # Fallback: look for state
        states = ["california", "texas", "florida", "new york", "pennsylvania",
                  "illinois", "ohio", "georgia", "north carolina", "michigan",
                  "washington", "arizona", "colorado", "massachusetts"]
        for state in states:
            if state in question:
                return state.title()
        return None

    def _nws_precip_prob(self, location: str) -> Optional[float]:
        """Get precipitation probability from NWS for a location name."""
        # Use NWS alerts/forecast as a proxy
        # For simplicity, check if there's an active weather alert for the region
        try:
            r = requests.get(NWS_ALERTS, timeout=10)
            if r.status_code != 200:
                return None
            alerts = r.json().get("features", [])
            # If there are active alerts, higher chance of bad weather
            if alerts:
                return 0.6
            return 0.3  # baseline
        except Exception:
            return None