"""
Kalshi REST API client — DEMO ENDPOINT (production API blocks cloud IPs).
Base URL: https://demo-api.kalshi.co/trade-api/v2
All trading is paper-mode (no real orders).
"""
import time
import logging
from typing import Optional
from .config import cfg
from .db import get_supabase

logger = logging.getLogger(__name__)


class KalshiClient:
    # Use demo endpoint (production api.elections.kalshi.com blocks cloud server IPs)
    BASE_URL = "https://demo-api.kalshi.co/trade-api/v2"
    HEADERS = {
        "Authorization": f"Bearer {cfg.KALSHI_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    def __init__(self):
        self.session = None
        self._supabase = None

    def _get_session(self):
        if self.session is None:
            import requests
            self.session = requests.Session()
            self.session.headers.update(self.HEADERS)
        return self.session

    def supabase(self):
        if self._supabase is None:
            self._supabase = get_supabase()
        return self._supabase

    def get(self, path: str, params: dict = None, retries: int = 3) -> dict:
        import requests
        url = f"{self.BASE_URL}{path}"
        for attempt in range(retries):
            try:
                r = self._get_session().get(url, params=params, timeout=15)
                r.raise_for_status()
                return r.json()
            except requests.exceptions.RequestException as e:
                logger.warning(f"Kalshi API error ({path}): {e}")
                if attempt == retries - 1:
                    logger.error(f"Kalshi API failed after {retries} attempts: {e}")
                    return {}
                time.sleep(2 ** attempt)
        return {}

    def post(self, path: str, data: dict = None, retries: int = 3) -> dict:
        import requests
        url = f"{self.BASE_URL}{path}"
        for attempt in range(retries):
            try:
                r = self._get_session().post(url, json=data, timeout=15)
                r.raise_for_status()
                return r.json()
            except requests.exceptions.RequestException as e:
                logger.warning(f"Kalshi API error (POST {path}): {e}")
                if attempt == retries - 1:
                    logger.error(f"Kalshi API failed after {retries} attempts: {e}")
                    return {}
                time.sleep(2 ** attempt)
        return {}

    # ── Markets ──────────────────────────────────────────────

    def get_markets(self, limit: int = 100, cursor: str = None,
                    ticker: str = None) -> dict:
        """
        Fetch markets from Kalshi demo API.
        Response: {markets: [...], cursor: ...}
        Demo API doesn't support 'status' filter — returns all markets.
        """
        params = {"limit": min(limit, 100)}
        if cursor:
            params["cursor"] = cursor
        if ticker:
            params["ticker"] = ticker
        return self.get("/markets", params)

    def get_all_markets(self) -> list[dict]:
        """Paginate through all markets."""
        markets = []
        cursor = None
        while True:
            result = self.get_markets(cursor=cursor)
            if not result:
                break
            markets.extend(result.get("markets", []))
            cursor = result.get("cursor")
            if not cursor:
                break
            if len(markets) > 500:  # safety cap for cron speed (demo has 5100+; filter later)
                break
        return markets

    def get_market(self, ticker: str) -> dict:
        """Get single market by ticker."""
        return self.get(f"/markets/{ticker}")

    def get_market_ticker(self, ticker: str) -> dict:
        """Best bid/ask for a market."""
        try:
            return self.get(f"/markets/{ticker}/ticker")
        except Exception:
            return {}

    # ── Orders (paper mode) ───────────────────────────────────

    def place_order(self, market_id: str, side: str, price: float,
                    quantity: int = 1) -> dict:
        """
        Place a paper trade order (no real order sent).
        side: 'yes' or 'no'
        price: e.g. 0.45 (= $0.45, win $0.55 if YES wins)
        """
        result = {
            "status": "paper",
            "market_id": market_id,
            "side": side,
            "yes_price": price,
            "count": quantity,
            "fill_price": price,
            "order_id": f"paper_{int(time.time()*1000)}",
            "message": "Paper trade — no real order sent",
        }
        print(f"  📝 [PAPER] {side.upper()} {quantity}x {market_id} @ ${price:.4f}")
        self._log_trade_signal(result)
        return result

    def _log_trade_signal(self, order: dict) -> None:
        """Log signal to Supabase."""
        try:
            self.supabase().table("market_snapshots").insert({
                "market_id": order["market_id"],
                "yes_bid": order.get("fill_price", order.get("yes_price")),
                "yes_ask": order.get("fill_price", order.get("yes_price")),
                "volume": 0,
            }).execute()
        except Exception as e:
            print(f"    ⚠️  Failed to log to Supabase: {e}")

    # ── Settlements ───────────────────────────────────────────

    def get_settlement_price(self, ticker: str) -> Optional[float]:
        """Get settlement price if market is resolved."""
        try:
            data = self.get_market(ticker)
            market = data.get("market", data)
            if market.get("status") == "settled":
                # settlement_price might be in cents or dollars
                sp = market.get("settlement_price", market.get("result", ""))
                if isinstance(sp, (int, float)):
                    sp = float(sp)
                    # If > 1, likely in cents (Kalshi sometimes uses cents); convert to dollars
                    return sp / 100 if sp > 1 else sp
        except Exception:
            pass
        return None

    # ── Health check ──────────────────────────────────────────

    def ping(self) -> bool:
        try:
            result = self.get("/markets", params={"limit": 1}, retries=1)
            return bool(result)
        except Exception:
            return False


def kalshi_client() -> KalshiClient:
    return KalshiClient()