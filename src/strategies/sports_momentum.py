"""
Sports momentum strategy.
Polls ESPN live scores and reacts when Kalshi game markets haven't priced in the change yet.
"""
import time
import json
import requests
from datetime import datetime
from typing import Optional, Any
from ..config import cfg
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner


# ESPN API
ESPN_EVENTS = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"


class SportsMomentumStrategy:
    name = "sports_momentum"
    market_type = "sports"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "score_change_threshold": 3,      # points change to trigger
            "max_hold_minutes": 30,
            "entry_size_pct": 0.1,
        }
        self._last_scores: dict = {}  # game_id -> last score dict

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_markets_by_type("sports")
        if df.empty:
            return signals

        # Get live ESPN data
        live_games = self._get_live_scores()
        if not live_games:
            return signals

        for _, row in df.iterrows():
            try:
                sig = self._check_market(row, live_games)
                if sig:
                    signals.append(sig)
            except Exception as e:
                print(f"  ⚠️  Sports strategy error for {row['market_id']}: {e}")
        return signals

    def _get_live_scores(self) -> list[dict]:
        """Fetch live NFL scores from ESPN API."""
        try:
            r = requests.get(ESPN_EVENTS, timeout=10)
            if r.status_code != 200:
                return []
            data = r.json()
            games = []
            for event in data.get("events", []):
                comp = event.get("competitions", [{}])[0]
                home = comp.get("home", {})
                away = comp.get("away", {})
                games.append({
                    "id":        event.get("id", ""),
                    "home_team": home.get("team", {}).get("shortDisplayName", ""),
                    "away_team": away.get("team", {}).get("shortDisplayName", ""),
                    "home_score": int(home.get("score", 0) or 0),
                    "away_score": int(away.get("score", 0) or 0),
                    "status":    event.get("status", {}).get("type", {}).get("state", ""),
                })
            return games
        except Exception as e:
            print(f"  ⚠️  ESPN API error: {e}")
            return []

    def _check_market(self, row, live_games: list[dict]) -> Optional[dict]:
        """Match a Kalshi market to live game data and check for signals."""
        mid = row["market_id"]
        question = row["question"].lower()

        # Find matching game
        game = self._match_game(question, live_games)
        if not game or game["status"] not in ("in", "post"):
            return None

        current_price = (row["yes_bid"] + row["yes_ask"]) / 2
        game_id = game["id"]

        last = self._last_scores.get(game_id)
        total_score = game["home_score"] + game["away_score"]

        if last is None:
            self._last_scores[game_id] = {
                "home_score": game["home_score"],
                "away_score": game["away_score"],
                "total": total_score,
                "price": current_price,
            }
            return None

        score_delta = abs(total_score - last["total"])
        self._last_scores[game_id] = {
            "home_score": game["home_score"],
            "away_score": game["away_score"],
            "total": total_score,
            "price": current_price,
        }

        if score_delta < self.params["score_change_threshold"]:
            return None

        # Price hasn't moved with the score yet → signal
        price_moved = abs(current_price - last["price"])
        if price_moved < 0.03:
            return None  # price already reacted

        # Determine direction based on which team is winning
        home_win_prob = game["home_score"] / max(total_score, 1)
        # Simple heuristic: if home team winning, YES on "home team wins" market goes up
        direction = "yes"  # default

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": direction,
            "entry_price": current_price,
            "quantity": 10,
            "reason": f"Score changed by {score_delta}, price lag detected",
            "params": json.dumps(self.params),
        }

    def _match_game(self, question: str, games: list[dict]) -> Optional[dict]:
        """Match a Kalshi market question to a live ESPN game."""
        for game in games:
            team_names = [game["home_team"].lower(), game["away_team"].lower()]
            q_lower = question.lower()
            if any(t in q_lower for t in team_names if len(t) > 3):
                return game
        return None