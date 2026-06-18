"""
Copy-trading strategies for Kalshi and Polymarket.
Simple premise: if a profitable trader is buying something, copy their position.
We can't see individual positions directly, but we CAN infer:
1. Unusual volume spikes (someone big moved in)
2. Sharp probability movements (smart money moving)
3. Market maker hedging signals
4. Cross-exchange flow (someone trading both Kalshi + Polymarket)

For Polymarket: we can track their public AMP (Automated Market Maker) data
to see when large positions are taken.

For Kalshi: track order flow and volume anomalies.

This is a simple v1: we detect "smart money" signals and follow them.
More sophisticated: track specific trader wallets if data is public.
"""
import json
import time
import statistics
from typing import Optional
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner
from ..db import get_supabase


class VolumeFollower:
    """
    Follow big money into markets.
    When volume spikes 5x above average AND price moves in same direction,
    it's likely an institutional player moved. We follow.

    This catches: news-driven plays, insider action, algorithmic signals we don't see.
    """
    name = "volume_follower"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "vol_spike_threshold": 5.0,     # 5x average volume = big player
            "min_price_move": 0.03,          # price must move 3 cents
            "lookback_ticks": 10,
            "take_profit_pct": 0.35,
            "stop_loss_pct": 0.15,
            "prob_exit_high": 0.92,
            "prob_exit_low": 0.08,
            "min_volume": 3000,
            "position_size_pct": 0.15,
            "fee_pct": 0.02,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]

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

        if mid_price < 0.02 or mid_price > 0.90:
            return None

        history = self._get_history(mid, lookback=self.params["lookback_ticks"])
        if len(history) < 5:
            return None

        volumes = [h.get("volume", 0) for h in history if h.get("volume", 0) > 0]
        if not volumes:
            return None

        avg_vol = statistics.mean(volumes[:-1]) if len(volumes) > 1 else volumes[0]
        curr_vol = volumes[-1]

        vol_ratio = curr_vol / max(avg_vol, 1)

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < 3:
            return None

        price_move = prices[-1] - prices[0]
        price_move_pct = price_move / max(prices[0], 0.01)

        if vol_ratio < self.params["vol_spike_threshold"]:
            return None

        if abs(price_move_pct) < 0.03:
            return None

        # Both conditions met: big volume + price move = institutional flow
        side = "yes" if price_move > 0 else "no"
        entry = prices[-1]
        tp_raw = entry * (1 + self.params["take_profit_pct"])
        net_tp = tp_raw - tp_raw * self.params["fee_pct"]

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
            "reason": (f"Volume follow: {vol_ratio:.0f}x vol spike + {price_move_pct:.0%} "
                       f"price move → copy smart money {side} @ {entry:.3f}"),
            "params": json.dumps(self.params),
        }

    def _get_history(self, market_id: str, lookback: int = 10) -> list:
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


class CrossExchangeFlow:
    """
    Detect when the same event is being traded on BOTH Kalshi and Polymarket,
    and price is misaligned between them. This creates:
    1. Arbitrage opportunity (buy one, sell the other)
    2. Flow signal: if one moves first, the other should follow

    Since we hold positions on both, we can:
    - Enter on the lagging exchange (expecting it to catch up)
    - Exit when alignment is restored

    This is a V1: just uses relative price direction, not actual cross-exchange data.
    """
    name = "cross_exchange_flow"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "min_price_diff": 0.05,      # 5% discrepancy between markets
            "lookback_ticks": 5,
            "take_profit_pct": 0.30,
            "prob_exit_high": 0.92,
            "prob_exit_low": 0.08,
            "min_volume": 3000,
            "fee_pct": 0.02,
        }

    def run(self) -> list[dict]:
        # For now, this is a placeholder that detects rapid moves
        # In a full impl, we'd also fetch Polymarket prices and compare
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]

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

        if mid_price < 0.10 or mid_price > 0.85:
            return None  # only mid-range for cross-exchange

        history = self._get_history(mid, lookback=self.params["lookback_ticks"] + 1)
        if len(history) < self.params["lookback_ticks"] + 1:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < self.params["lookback_ticks"] + 1:
            return None

        old_price = prices[-(self.params["lookback_ticks"] + 1)]
        new_price = prices[-1]
        shift_pct = (new_price - old_price) / max(old_price, 0.01)

        # Rapid sustained shift = cross-exchange flow signal
        # Check if ALL recent ticks moved in same direction
        direction = 1 if shift_pct > 0 else -1
        ticks_same_dir = sum(
            1 for i in range(1, len(prices))
            if (prices[i] - prices[i-1]) * direction > 0.01
        )

        if ticks_same_dir < self.params["lookback_ticks"] - 1:
            return None  # not a clean directional move

        side = "yes" if shift_pct > 0 else "no"
        entry = new_price
        tp_raw = entry * (1 + self.params["take_profit_pct"])
        net_tp = tp_raw - tp_raw * self.params["fee_pct"]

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
            "reason": (f"Cross-exchange flow: clean {shift_pct:+.0%} move in "
                       f"{self.params['lookback_ticks']} ticks → {side}"),
            "params": json.dumps(self.params),
        }

    def _get_history(self, market_id: str, lookback: int = 10) -> list:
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


class PolymarketKalshiMirror:
    """
    Mirror Polymarket positions to Kalshi (and vice versa).
    Assumption: profitable positions on one exchange will replicate on the other
    because they track the same underlying event.

    V1: Detect markets that exist on BOTH exchanges (by similar event name)
    and follow the direction that's winning on one to bet on the other.

    Without direct API access to Polymarket positions, we use:
    - Market momentum direction as proxy
    - Volume concentration as proxy for "smart money"

    In a full v2, this would fetch Polymarket order books via their public API.
    """
    name = "polymarket_kalshi_mirror"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "price_diff_threshold": 0.08,   # 8% price gap between related markets
            "momentum_period": 3,
            "take_profit_pct": 0.35,
            "prob_exit_high": 0.90,
            "prob_exit_low": 0.10,
            "min_volume": 5000,
            "fee_pct": 0.02,
        }

    def run(self) -> list[dict]:
        """
        Detect "mirror" opportunities:
        - Same underlying event has related markets
        - One market's price is moving while another hasn't responded yet
        - We bet on the laggard catching up
        """
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["yes_bid"] >= 0.05]
        df = df[df["yes_bid"] <= 0.80]

        # Group by event (extract event name from ticker)
        event_groups = self._group_by_event(df)

        for event, markets in event_groups.items():
            if len(markets) < 2:
                continue
            try:
                sig = self._check_event_group(event, markets)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _group_by_event(self, df) -> dict:
        """Group markets by event ticker prefix."""
        groups = {}
        for _, row in df.iterrows():
            ticker = row["market_id"]
            # Extract event prefix: KXMLBGAME-26JUN202110PITCOL-SPREAD → KXMLBGAME-26JUN202110PITCOL
            parts = ticker.split("-")
            if len(parts) >= 3:
                event = "-".join(parts[:-1])
            else:
                event = parts[0]
            if event not in groups:
                groups[event] = []
            groups[event].append(row)
        return groups

    def _check_event_group(self, event: str, markets) -> Optional[dict]:
        """Check if related markets have diverged (arbitrage/mirror signal)."""
        if len(markets) < 2:
            return None

        # Sort by price
        sorted_markets = sorted(markets, key=lambda r: r["yes_bid"])
        cheapest = sorted_markets[0]
        expensive = sorted_markets[-1]

        price_gap = expensive["yes_bid"] - cheapest["yes_bid"]

        # If spread between related markets > threshold, one is mispriced
        if price_gap < self.params["price_diff_threshold"]:
            return None

        # Check momentum of cheapest (should be moving up if it's underpriced)
        history = self._get_history(cheapest["market_id"], lookback=5)
        if len(history) < 3:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < 3:
            return None

        recent_move = (prices[-1] - prices[0]) / max(prices[0], 0.01)

        # If cheapest is getting cheaper → short it (it's underperforming)
        # If cheapest is getting more expensive → buy it (catching up)
        if recent_move > 0.03:
            entry = prices[-1]
            tp_raw = entry * (1 + self.params["take_profit_pct"])
            net_tp = tp_raw - tp_raw * self.params["fee_pct"]
            return {
                "strategy": self.name,
                "market_id": cheapest["market_id"],
                "question": cheapest["question"],
                "side": "yes",
                "entry_price": entry,
                "exit_price": net_tp,
                "prob_exit_threshold": self.params["prob_exit_high"],
                "quantity": 10,
                "reason": (f"Mirror: {event} cheap market catching up {recent_move:+.0%} "
                           f"from {prices[0]:.3f}→{prices[-1]:.3f} (gap ${price_gap:.2f})"),
                "params": json.dumps(self.params),
            }
        elif recent_move < -0.03:
            entry = prices[-1]
            tp_raw = entry * (1 + self.params["take_profit_pct"])
            net_tp = tp_raw - tp_raw * self.params["fee_pct"]
            return {
                "strategy": self.name,
                "market_id": cheapest["market_id"],
                "question": cheapest["question"],
                "side": "no",
                "entry_price": entry,
                "exit_price": net_tp,
                "prob_exit_threshold": self.params["prob_exit_low"],
                "quantity": 10,
                "reason": (f"Mirror: {event} cheap market diverging {recent_move:+.0%}"),
                "params": json.dumps(self.params),
            }
        return None

    def _get_history(self, market_id: str, lookback: int = 10) -> list:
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


ALL_COPY_STRATEGIES = [
    VolumeFollower,
    CrossExchangeFlow,
    PolymarketKalshiMirror,
]


def run_copy_strategies() -> list[dict]:
    """Run all copy-trading strategies."""
    all_signals = []
    seen = set()
    for StratClass in ALL_COPY_STRATEGIES:
        try:
            strat = StratClass()
            signals = strat.run()
            for sig in signals:
                key = (sig["market_id"], sig["side"])
                if key not in seen:
                    seen.add(key)
                    all_signals.append(sig)
        except Exception:
            pass
    return all_signals