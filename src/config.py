"""
Kalshi Trading Engine — Configuration
Loads all env vars from ~/.env.kalshi (project-level override) or ~/.env.kalshi system file.
"""
import os
from pathlib import Path
from dotenv import load_dotenv
from dataclasses import dataclass, field
from typing import Optional


ENV_PATH = Path(__file__).parent.parent / ".env"
HOME_ENV = Path.home() / ".env.kalshi"


def load() -> None:
    """Load env vars from project .env, falling back to ~/.env.kalshi"""
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH)
    elif HOME_ENV.exists():
        load_dotenv(HOME_ENV)


load()


@dataclass
class Config:
    # — Kalshi —
    KALSHI_API_KEY: str = os.getenv("KALSHI_API_KEY", "")
    KALSHI_RSA_KEY_PATH: str = os.getenv("KALSHI_RSA_KEY_PATH", "./kalshi_private_key.pem")
    KALSHI_BASE_URL: str = os.getenv("KALSHI_BASE_URL", "https://api.elections.kalshi.com/trade-api/v2")
    KALSHI_WS_URL: str = os.getenv("KALSHI_WS_URL", "wss://api.elections.kalshi.com/trade-api/ws/v2")

    # — Supabase —
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "")
    SUPABASE_DB_HOST: str = os.getenv("SUPABASE_DB_HOST", "")
    SUPABASE_DB_PORT: str = os.getenv("SUPABASE_DB_PORT", "5432")
    SUPABASE_DB_USER: str = os.getenv("SUPABASE_DB_USER", "postgres")
    SUPABASE_DB_PASSWORD: str = os.getenv("SUPABASE_DB_PASSWORD", "")
    SUPABASE_DB_NAME: str = os.getenv("SUPABASE_DB_NAME", "postgres")

    # — Data feed bases —
    COINGECKO_BASE: str = os.getenv("COINGECKO_BASE", "https://api.coingecko.com/api/v3")
    BINANCE_BASE: str = os.getenv("BINANCE_BASE", "https://api.binance.com/api/v3")
    ESPN_BASE: str = os.getenv("ESPN_BASE", "https://site.api.espn.com/apis/site/v2/sports")
    NWS_BASE: str = os.getenv("NWS_BASE", "https://api.weather.gov")
    ODDS_API_KEY: str = os.getenv("ODDS_API_KEY", "")
    ODDS_API_BASE: str = os.getenv("ODDS_API_BASE", "https://api.the-odds-api.com/v4")
    NEWSDATA_API_KEY: str = os.getenv("NEWSDATA_API_KEY", "")
    NEWSDATA_BASE: str = os.getenv("NEWSDATA_BASE", "https://newsdata.io/api/1")
    OPENWEATHER_API_KEY: str = os.getenv("OPENWEATHER_API_KEY", "")
    OPENWEATHER_BASE: str = os.getenv("OPENWEATHER_BASE", "https://api.openweathermap.org/data/2.5")
    FRED_API_KEY: str = os.getenv("FRED_API_KEY", "")
    FRED_BASE: str = os.getenv("FRED_BASE", "https://api.stlouisfed.org/fred")
    POLYMARKET_API_URL: str = os.getenv("POLYMARKET_API_URL", "https://clob.polymarket.com")

    # — Trading limits (paper) —
    MAX_CONCURRENT_TRADES: int = 5
    PER_STRATEGY_CAPITAL: float = 100.0
    MAX_DRAWDOWN: float = 0.25
    MAX_TRADES_PER_STRATEGY: int = 4
    TRADE_SIZE: float = 20.0
    MAX_TRADE_SIZE: float = 500.0  # dollars
    MIN_SPREAD_TO_TRADE: float = 0.03  # 3 cents

    def validate(self) -> list[str]:
        """Return list of missing required keys."""
        missing = []
        if not self.KALSHI_API_KEY:
            missing.append("KALSHI_API_KEY")
        if not self.SUPABASE_URL:
            missing.append("SUPABASE_URL")
        if not self.SUPABASE_SERVICE_KEY:
            missing.append("SUPABASE_SERVICE_KEY")
        return missing


cfg = Config()
missing = cfg.validate()
if missing:
    print(f"WARNING: Missing config keys: {missing}")