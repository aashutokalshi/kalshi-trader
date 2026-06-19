"""
Kalshi REST API client v2 with proper RSA signature authentication.
"""

import time
import logging
import base64
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding
from .config import cfg
from .db import get_supabase

logger = logging.getLogger(__name__)


class KalshiClient:
    BASE_URL = cfg.KALSHI_BASE_URL

    def __init__(self):
        self.session = None
        self._supabase = None
        self._private_key = None
        self._api_key_id = cfg.KALSHI_API_KEY
        self._rsa_key_path = getattr(cfg, 'KALSHI_RSA_KEY_PATH', None)

    def _load_private_key(self):
        if self._private_key is None:
            if not self._rsa_key_path:
                raise ValueError("KALSHI_RSA_KEY_PATH not set in environment")
            with open(self._rsa_key_path, "rb") as f:
                self._private_key = serialization.load_pem_private_key(
                    f.read(), password=None
                )
        return self._private_key

    def _create_signature(self, timestamp: str, method: str, path: str) -> str:
        """Create RSA-PSS signature as required by Kalshi API."""
        private_key = self._load_private_key()
        path_without_query = path.split('?')[0]
        message = f"{timestamp}{method}{path_without_query}".encode('utf-8')

        signature = private_key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.DIGEST_LENGTH
            ),
            hashes.SHA256()
        )
        return base64.b64encode(signature).decode('utf-8')

    def _get_auth_headers(self, method: str, path: str) -> dict:
        timestamp = str(int(datetime.now().timestamp() * 1000))
        sign_path = urlparse(self.BASE_URL + path).path
        signature = self._create_signature(timestamp, method, sign_path)

        return {
            "KALSHI-ACCESS-KEY": self._api_key_id,
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
            "KALSHI-ACCESS-SIGNATURE": signature,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def get(self, path: str, params: dict = None, retries: int = 4) -> dict:
        import requests
        url = f"{self.BASE_URL}{path}"

        for attempt in range(retries):
            try:
                headers = self._get_auth_headers("GET", path)
                r = requests.get(url, headers=headers, params=params, timeout=20)
                r.raise_for_status()
                return r.json()
            except Exception as e:
                logger.warning(f"Kalshi API error ({path}): {e}")
                if attempt == retries - 1:
                    logger.error(f"Kalshi API failed after {retries} attempts")
                    return {}
                time.sleep(min(4, 1.5 ** attempt))
        return {}

    def post(self, path: str, data: dict = None, retries: int = 4) -> dict:
        import requests
        url = f"{self.BASE_URL}{path}"

        for attempt in range(retries):
            try:
                headers = self._get_auth_headers("POST", path)
                r = requests.post(url, headers=headers, json=data, timeout=20)
                r.raise_for_status()
                return r.json()
            except Exception as e:
                logger.warning(f"Kalshi API error POST ({path}): {e}")
                if attempt == retries - 1:
                    logger.error(f"Kalshi API failed after {retries} attempts")
                    return {}
                time.sleep(min(4, 1.5 ** attempt))
        return {}

    def supabase(self):
        if self._supabase is None:
            self._supabase = get_supabase()
        return self._supabase

    def get_orderbook(self, ticker: str) -> dict:
        return self.get(f"/markets/{ticker}/orderbook")

    def get_market_price(self, ticker: str) -> dict:
        ob = self.get_orderbook(ticker)
        yes = ob.get("yes", {})
        bids = yes.get("bids", [])
        asks = yes.get("asks", [])

        best_bid = bids[0]["price"] / 100 if bids else 0
        best_ask = asks[0]["price"] / 100 if asks else 0
        mid = (best_bid + best_ask) / 2 if best_bid and best_ask else 0

        return {
            "ticker": ticker,
            "yes_bid": round(best_bid, 4),
            "yes_ask": round(best_ask, 4),
            "mid_price": round(mid, 4),
            "spread": round(best_ask - best_bid, 4) if best_bid and best_ask else 0
        }