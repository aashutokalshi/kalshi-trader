"""All strategies registered for the trading engine."""
from .weather_momentum import WeatherMomentumStrategy
from .sports_momentum import SportsMomentumStrategy
from .odds_arb import OddsArbStrategy
from .polymarket_arb import PolymarketArbStrategy
from .short_term import SportsScalper, SportsMomentumScalper, CrossMarketArbitrage, LiquiditySpikeHunter
from .early_exit import (
    ProbThresholdExit,
    InGameSportsExit,
    RapidShiftExit,
    TrailingStopExit,
    run_all_strategies as run_early_exit_strategies,
)
from .copy_trading import (
    VolumeFollower,
    CrossExchangeFlow,
    PolymarketKalshiMirror,
    run_copy_strategies,
)
from .biased_strategies import (
    FavouriteLongshotBias,
    SafeCompounder,
    InformedFlow,
    DipReversal,
    run_bias_strategies,
)


STRATEGIES = {
    # Original
    "weather_momentum": WeatherMomentumStrategy,
    "sports_momentum": SportsMomentumStrategy,
    "odds_arb": OddsArbStrategy,
    "polymarket_arb": PolymarketArbStrategy,
    # Short-term (aggressive v2 with lowered thresholds + new LiquiditySpikeHunter hybrid from backtest analysis)
    "sports_scalper": SportsScalper,
    "sports_momentum_scalper": SportsMomentumScalper,
    "cross_market_arb": CrossMarketArbitrage,
    "liquidity_spike_hunter": LiquiditySpikeHunter,  # new: high-freq liquidity surges + momentum, 5min holds, early 10% TP
    # Early exit (fund unblocking)
    "prob_threshold_exit": ProbThresholdExit,
    "ingame_sports_exit": InGameSportsExit,
    "rapid_shift_exit": RapidShiftExit,
    "trailing_stop_exit": TrailingStopExit,
    # Copy trading
    "volume_follower": VolumeFollower,
    "cross_exchange_flow": CrossExchangeFlow,
    "polymarket_kalshi_mirror": PolymarketKalshiMirror,
    # Bias-based (research-backed)
    "favourite_longshot": FavouriteLongshotBias,
    "safe_compounder": SafeCompounder,
    "informed_flow": InformedFlow,
    "dip_reversal": DipReversal,
}


def get_strategy(name: str):
    cls = STRATEGIES.get(name)
    return cls() if cls else None


def run_all_strategies() -> list[dict]:
    """Run all strategies and collect unique signals."""
    all_signals = []
    seen = set()

    for name, cls in STRATEGIES.items():
        try:
            instance = cls()
            signals = instance.run()
            for sig in signals:
                key = (sig["market_id"], sig["side"])
                if key not in seen:
                    seen.add(key)
                    all_signals.append(sig)
        except Exception as e:
            print(f"  ⚠️  Strategy {name} failed: {e}")

    return all_signals


def run_early_exit_only() -> list[dict]:
    """Run only early-exit strategies (fund unblocking focus)."""
    return run_early_exit_strategies()


def run_copy_only() -> list[dict]:
    """Run only copy-trading strategies."""
    return run_copy_strategies()


def run_bias_only() -> list[dict]:
    """Run only research-backed bias strategies."""
    return run_bias_strategies()