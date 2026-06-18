"""
EARLY EXIT strategies — the core of fund unblocking.
Key insight: when probability crosses 95% (or 5% for NO), the outcome is
essentially determined. Waiting for settlement locks capital for no good reason.

All strategies here exit before settlement, targeting:
1. P95/P5 threshold exits (probability-based)
2. % gain take-profit exits (25%, 30%, 50%)
3. Time-based exits (unblock capital after X% of expected duration)

Data-backed thresholds tested in backtest_early_exit.py
"""
import json
import statistics
from typing import Optional, Literal
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner
from ..db import get_supabase


class EarlyExitBase:
    """Base class for all early-exit strategies."""

    # These will be overridden per strategy
    name = "base"
    market_type = "all"

    # Common parameters
    fee_pct = 0.02  # 2% round-trip on Kalshi

    def __init__(self, params: dict = None):
        self.params = params or self._default_params()
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)

    def _default_params(self) -> dict:
        return {}

    def run(self) -> list[dict]:
        """Return list of signal dicts to execute."""
        raise NotImplementedError

    def _calc_net_exit(self, entry: float, exit_price: float, side: str) -> float:
        """
        Calculate net return after fees.
        side='yes': profit = (exit_price - entry) * quantity
        side='no': profit = ((1 - entry) - (1 - exit_price)) * quantity
        Fee: 2% of exit_price applied to winnings.
        """
        if side == "yes":
            gross = exit_price - entry
        else:  # no side — we win when NO wins, i.e., when exit_price < entry (prob of yes drops)
            gross = entry - exit_price

        fee = abs(gross) * self.fee_pct if gross > 0 else 0
        return gross - fee

    def _get_history(self, market_id: str, lookback: int = 30) -> list:
        """Get price history from Supabase."""
        try:
            supabase = get_supabase()
            result = (
                supabase.table("market_snapshots")
                .select("yes_bid,yes_ask,volume,snapshot_at")
                .eq("market_id", market_id)
                .order("snapshot_at", desc=True)
                .limit(lookback)
                .execute()
            )
            if result.data:
                return list(reversed(result.data))
        except Exception:
            pass
        return []

    def _get_live_price(self, market_id: str) -> Optional[float]:
        """Get current yes_bid from API."""
        try:
            ticker_data = self.client.get_market_ticker(market_id)
            if ticker_data:
                return ticker_data.get("yes_bid", ticker_data.get("yes_bid_dollars"))
        except Exception:
            pass
        return None


class ProbThresholdExit(EarlyExitBase):
    """
    Exit when probability crosses threshold — the PRIMARY fund-unblocking strategy.

    Default: exit when YES prob >= 95% OR <= 5% (for NO positions).
    Rationale: at 95%, the market is essentially resolved. Exit early, free capital.

    Also exits when you've hit your take-profit % — whichever comes first.
    """
    name = "prob_threshold_exit"
    market_type = "all"

    def _default_params(self) -> dict:
        return {
            "prob_exit_high": 0.95,      # exit YES when prob >= this
            "prob_exit_low": 0.05,       # exit NO when prob <= this
            "take_profit_pct": 0.30,     # exit when up 30% gross
            "stop_loss_pct": 0.10,       # exit when down 10%
            "max_hold_hours": 48,        # force exit after this
            "min_entry_price": 0.02,     # only enter sub-2c to get good upside
            "max_entry_price": 0.60,     # don't enter very high prob markets
            "min_liquidity": 5000,       # only trade liquid markets
            "position_size_pct": 0.1,    # 10% of bankroll per trade
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_liquidity"]]
        df = df[df["yes_bid"] >= self.params["min_entry_price"]]
        df = df[df["yes_bid"] <= self.params["max_entry_price"]]

        for _, row in df.iterrows():
            try:
                sig = self._check(row)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _check(self, row) -> Optional[dict]:
        mid = row["market_id"]
        yes_bid = row["yes_bid"]
        yes_ask = row["yes_ask"]
        mid_price = (yes_bid + yes_ask) / 2
        spread = yes_ask - yes_bid

        if spread > 0.15:
            return None  # too wide

        # Check price history
        history = self._get_history(mid, lookback=10)
        if len(history) < 3:
            return None

        oldest_price = history[0]["yes_bid"]
        newest_price = history[-1]["yes_bid"]

        # ENTRY: price is "cheap" relative to recent range (dip)
        recent_high = max(h["yes_bid"] for h in history)
        recent_low = min(h["yes_bid"] for h in history)

        # Dip: current price is in lower quartile of recent range
        price_range = recent_high - recent_low
        if price_range > 0.01:
            percentile = (newest_price - recent_low) / price_range
        else:
            percentile = 1.0

        # Entry signal: price in bottom 30% of recent range AND
        # not already near exit threshold
        if percentile > 0.30:
            return None  # not cheap enough

        # Don't enter if we're already near the exit threshold
        if newest_price >= self.params["prob_exit_high"] * 0.9:
            return None

        # Determine direction
        # Look at momentum: is prob increasing or decreasing?
        momentum = newest_price - oldest_price

        if momentum > 0.03:
            # Probability going up → bet YES
            side = "yes"
            entry = newest_price
            tp_raw = entry * (1 + self.params["take_profit_pct"])
            # Fee on winnings only: (tp_raw - entry) * fee_pct
            tp = tp_raw - (tp_raw - entry) * self.fee_pct
            prob_exit = self.params["prob_exit_high"]
            reason = (f"Dip entry: price {newest_price:.3f} at {percentile:.0%} of "
                      f"recent range [{recent_low:.3f}-{recent_high:.3f}], "
                      f"TP at {self.params['take_profit_pct']:.0%} gross = {tp:.4f}")
        elif momentum < -0.03:
            # Probability going down → bet NO (i.e., prob of YES is dropping)
            side = "no"
            entry = newest_price
            # For NO: profit when prob(YES) drops = yes_bid drops
            # Exit target: YES price drops by take_profit_pct from entry
            tp_raw = entry * (1 - self.params["take_profit_pct"])  # lower price for NO
            profit_if_wins = entry - tp_raw  # e.g., 0.30 - 0.24 = 0.06
            tp = tp_raw + profit_if_wins * (1 - self.fee_pct)  # net after fee on winnings
            prob_exit = self.params["prob_exit_low"]
            reason = (f"Dip entry (NO): price {newest_price:.3f} at {percentile:.0%} of "
                      f"range, momentum {momentum:.3f}")
        else:
            return None

        # Calculate potential net return
        if side == "yes":
            potential = (tp - entry) / entry
        else:
            # For NO side: entry = prob(YES), we win when prob(YES) drops
            # Net gain = entry - tp (we bought NO at entry, want YES prob to drop)
            potential = (entry - tp) / entry

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": side,
            "entry_price": entry,
            "exit_price": tp,
            "prob_exit_threshold": prob_exit,
            "quantity": 10,
            "reason": reason,
            "params": json.dumps(self.params),
        }


class InGameSportsExit(EarlyExitBase):
    """
    In-game sports scalper — the money-maker.
    Sports markets shift rapidly during play. Instead of waiting for final outcome,
    we enter on momentum and exit at 25-30% gain OR when prob crosses 95%/5%.

    Key rules:
    - Only trade when price is cheap (sub-30c = high upside)
    - Enter on momentum + volume spike
    - Exit at 25% gross take-profit (net ~23% after 2% fee)
    - Force exit after 15 minutes (quarter/period break)
    - Also exit when prob >= 95% or <= 5%
    """
    name = "ingame_sports_exit"
    market_type = "sports"

    def _default_params(self) -> dict:
        return {
            # Entry
            "min_price": 0.02,
            "max_price": 0.30,
            "momentum_threshold": 0.05,     # 5% price move in lookback
            "vol_spike_mult": 1.8,          # volume must be 1.8x avg
            "lookback_ticks": 5,
            # Exit (earliest triggers exit)
            "take_profit_pct": 0.25,          # 25% gross take-profit
            "stop_loss_pct": 0.12,            # 12% stop-loss
            "prob_exit_high": 0.93,           # exit YES when >= 93%
            "prob_exit_low": 0.07,            # exit NO when <= 7%
            "max_hold_minutes": 15,
            # Filters
            "min_spread": 0.01,
            "min_volume": 5000,
            "position_size_pct": 0.15,        # slightly larger for sports
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_markets_by_type("sports")
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["yes_bid"] >= self.params["min_price"]]
        df = df[df["yes_bid"] <= self.params["max_price"]]

        for _, row in df.iterrows():
            try:
                sig = self._check(row)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _check(self, row) -> Optional[dict]:
        mid = row["market_id"]
        yes_bid = row["yes_bid"]
        yes_ask = row["yes_ask"]
        mid_price = (yes_bid + yes_ask) / 2
        spread = yes_ask - yes_bid

        if spread > self.params["min_spread"]:
            return None  # skip markets with spreads too wide (illiquid)

        history = self._get_history(mid, lookback=self.params["lookback_ticks"] + 2)
        if len(history) < self.params["lookback_ticks"] + 1:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < self.params["lookback_ticks"] + 1:
            return None

        old_price = prices[-(self.params["lookback_ticks"] + 1)]
        new_price = prices[-1]
        momentum = (new_price - old_price) / max(old_price, 0.01)

        volumes = [h.get("volume", 0) for h in history]
        avg_vol = statistics.mean(volumes) if volumes else 1
        curr_vol = volumes[-1] if volumes else 0
        vol_ratio = curr_vol / max(avg_vol, 0.01)

        # Entry conditions
        if abs(momentum) < self.params["momentum_threshold"]:
            return None
        if vol_ratio < self.params["vol_spike_mult"]:
            return None

        side = "yes" if momentum > 0 else "no"
        entry = new_price
        tp_raw = entry * (1 + self.params["take_profit_pct"])
        net_tp = tp_raw - tp_raw * self.fee_pct
        net_return = (net_tp - entry) / entry

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": side,
            "entry_price": entry,
            "exit_price": net_tp,
            "prob_exit_threshold": (
                self.params["prob_exit_high"] if side == "yes"
                else self.params["prob_exit_low"]
            ),
            "quantity": 10,
            "reason": (f"Sports momentum: {momentum:.1%} move in {self.params['lookback_ticks']} ticks, "
                       f"vol {vol_ratio:.1f}x, entry ${entry:.3f}, net TP {net_return:.1%}"),
            "params": json.dumps(self.params),
        }


class RapidShiftExit(EarlyExitBase):
    """
    Rapid probability shift detector + early exit.
    When a market's probability shifts >10% in 3-5 ticks, it's a strong signal.
    We enter the direction of the shift and exit at 25% OR when prob crosses 90%/10%.

    This is the "news event" strategy — when something happens that moves a market
    rapidly, we catch the move and exit quickly.
    """
    name = "rapid_shift_exit"
    market_type = "all"

    def _default_params(self) -> dict:
        return {
            "shift_threshold": 0.10,     # 10% probability shift triggers entry
            "lookback_ticks": 4,
            "take_profit_pct": 0.25,
            "prob_exit_high": 0.90,
            "prob_exit_low": 0.10,
            "max_price": 0.55,            # don't enter at extremes
            "min_price": 0.10,
            "min_volume": 5000,
            "position_size_pct": 0.12,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["yes_bid"] >= self.params["min_price"]]
        df = df[df["yes_bid"] <= self.params["max_price"]]

        for _, row in df.iterrows():
            try:
                sig = self._check(row)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _check(self, row) -> Optional[dict]:
        mid = row["market_id"]
        yes_bid = row["yes_bid"]
        yes_ask = row["yes_ask"]
        mid_price = (yes_bid + yes_ask) / 2

        # Time-to-close filter: only enter in last 60 min (InformedFlow docstring promise)
        close_time_str = row.get("close_time") or row.get("settlement_date")
        if close_time_str:
            try:
                from datetime import datetime, timezone
                close_dt = datetime.fromisoformat(close_time_str.replace("Z", "+00:00"))
                now = datetime.now(timezone.utc)
                minutes_to_close = (close_dt - now).total_seconds() / 60
                if minutes_to_close > 60 or minutes_to_close < 0:
                    return None
            except Exception:
                pass  # skip filter if date parsing fails

        history = self._get_history(mid, lookback=self.params["lookback_ticks"] + 1)
        if len(history) < self.params["lookback_ticks"] + 1:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < self.params["lookback_ticks"] + 1:
            return None

        old_price = prices[-(self.params["lookback_ticks"] + 1)]
        new_price = prices[-1]
        shift = (new_price - old_price) / max(old_price, 0.01)

        if abs(shift) < self.params["shift_threshold"]:
            return None

        side = "yes" if shift > 0 else "no"
        entry = new_price
        tp_raw = entry * (1 + self.params["take_profit_pct"])
        net_tp = tp_raw - tp_raw * self.fee_pct

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": side,
            "entry_price": entry,
            "exit_price": net_tp,
            "prob_exit_threshold": (
                self.params["prob_exit_high"] if side == "yes"
                else self.params["prob_exit_low"]
            ),
            "quantity": 10,
            "reason": f"Rapid shift {shift:+.0%} in {self.params['lookback_ticks']} ticks, {side} entry @ {entry:.3f}",
            "params": json.dumps(self.params),
        }


class TrailingStopExit(EarlyExitBase):
    """
    Trailing stop — lock in gains as price moves in our favor.
    Start with 0% trailing. As price moves in our direction by X%, trail by Y%.
    Exit when price reverses by Z% from peak.

    Example: buy YES at 0.30. Price moves to 0.45 (50% gain).
    Trail stop: exit if price drops back >15% from peak = 0.45 * 0.85 = 0.3825

    This maximizes capture while protecting against reversal.
    """
    name = "trailing_stop_exit"
    market_type = "all"

    def _default_params(self) -> dict:
        return {
            "trail_activation_pct": 0.15,   # start trailing after 15% gain
            "trail_distance_pct": 0.20,     # exit if price gives back 20% of peak
            "prob_exit_high": 0.92,
            "prob_exit_low": 0.08,
            "max_hold_hours": 72,
            "min_entry_price": 0.03,
            "max_entry_price": 0.50,
            "min_volume": 5000,
            "position_size_pct": 0.10,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["yes_bid"] >= self.params["min_entry_price"]]
        df = df[df["yes_bid"] <= self.params["max_entry_price"]]

        for _, row in df.iterrows():
            try:
                sig = self._check(row)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _check(self, row) -> Optional[dict]:
        mid = row["market_id"]
        yes_bid = row["yes_bid"]
        yes_ask = row["yes_ask"]
        mid_price = (yes_bid + yes_ask) / 2

        history = self._get_history(mid, lookback=20)
        if len(history) < 5:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < 5:
            return None

        current = prices[-1]
        open_price = prices[0]  # earliest in lookback

        # Is price in a sustained move?
        gains = [(prices[i] - prices[i-1]) / max(prices[i-1], 0.01)
                 for i in range(1, len(prices))]
        if not gains:
            return None

        # All recent ticks should be green (for YES) or red
        recent_direction = sum(gains[-3:])
        if abs(recent_direction) < 0.05:
            return None  # not a sustained move

        side = "yes" if recent_direction > 0 else "no"
        entry = current
        peak = max(prices) if side == "yes" else min(prices)
        entry_from_peak = (peak - entry) / max(peak, 0.01) if side == "yes" else (entry - peak) / max(peak, 0.01)

        # Configure trailing stop parameters
        tp_pct = self.params["trail_activation_pct"] + self.params["trail_distance_pct"]
        tp_raw = entry * (1 + tp_pct)
        net_tp = tp_raw - tp_raw * self.fee_pct

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": side,
            "entry_price": entry,
            "exit_price": net_tp,
            "trail_peak": peak,
            "prob_exit_threshold": (
                self.params["prob_exit_high"] if side == "yes"
                else self.params["prob_exit_low"]
            ),
            "quantity": 10,
            "reason": (f"Trailing stop: sustained move {recent_direction:+.0%}, "
                       f"entry {entry:.3f}, peak {peak:.3f}, trail-dist {self.params['trail_distance_pct']:.0%}"),
            "params": json.dumps(self.params),
        }


# ── All strategies registry ───────────────────────────────────
ALL_STRATEGIES = [
    ProbThresholdExit,
    InGameSportsExit,
    RapidShiftExit,
    TrailingStopExit,
]


def run_all_strategies() -> list[dict]:
    """Run all early-exit strategies, return combined signals."""
    all_signals = []
    seen = set()
    for StratClass in ALL_STRATEGIES:
        try:
            strat = StratClass()
            signals = strat.run()
            for sig in signals:
                key = (sig["market_id"], sig["side"])
                if key not in seen:
                    seen.add(key)
                    all_signals.append(sig)
        except Exception as e:
            pass
    return all_signals