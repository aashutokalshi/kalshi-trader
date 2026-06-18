"""All strategies registered for the trading engine."""
from .weather_momentum import WeatherMomentumStrategy
from .sports_momentum import SportsMomentumStrategy
from .odds_arb import OddsArbStrategy
from .polymarket_arb import PolymarketArbStrategy


STRATEGIES = {
    "weather_momentum": WeatherMomentumStrategy,
    "sports_momentum": SportsMomentumStrategy,
    "odds_arb": OddsArbStrategy,
    "polymarket_arb": PolymarketArbStrategy,
}


def get_strategy(name: str):
    cls = STRATEGIES.get(name)
    return cls() if cls else None


def run_all_strategies() -> list[dict]:
    """Run all strategies and collect signals."""
    all_signals = []
    for name, cls in STRATEGIES.items():
        try:
            instance = cls()
            signals = instance.run()
            if signals:
                all_signals.extend(signals)
        except Exception as e:
            print(f"  ⚠️  Strategy {name} failed: {e}")
    return all_signals