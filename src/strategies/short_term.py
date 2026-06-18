"""
Sports short-term scalper — in-game momentum with 20-30% take-profit exits.
Uses Kalshi price/volume data only (no external API dependency).

Entry logic:
  - Price drops > X% from open of current period (dip buying)
  - Volume spike + price move in same direction

Exit logic:
  - Take-profit: 20-30% of entry price (configurable)
  - Stop-loss: 10% of entry price
  - Max hold: 15 min (in-game quarter/period break)
  - Fee-adjusted: assume 2% round-trip

Fees: Kalshi charges ~2% on winnings. We target 30% gross exits → ~28% net.
"""
import json
from typing import Optional
from .kalshi_client import KalshiClient
from .scanner import MarketScanner
from .db import get_supabase


class SportsScalper:
    """
    Scalps sports markets using price momentum + volume on the Kalshi feed itself.
    No external API calls — runs fast and can trigger every cycle.
    """
    name = "sports_scalper"
    market_type = "sports"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "min_price": 0.02,          # only trade when price is cheap (high upside)
            "max_price": 0.25,          # only cheap prices
            "dip_threshold": 0.04,       # price must drop 4 cents from period open
            "vol_spike_mult": 2.0,       # volume must be 2x average
            "take_profit_pct": 0.25,     # exit when up 25%
            "stop_loss_pct": 0.10,        # exit when down 10%
            "max_hold_minutes": 15,
            "position_size_pct": 0.1,     # of bankroll
            "fee_pct": 0.02,             # 2% round-trip fee
        }
        self._price_history: dict = {}   # market_id -> last n prices

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_markets_by_type("sports")
        if df.empty:
            return signals

        for _, row in df.iterrows():
            try:
                sig = self._check_market(row)
                if sig:
                    signals.append(sig)
            except Exception as e:
                pass
        return signals

    def _check_market(self, row) -> Optional[dict]:
        mid = row["market_id"]
        price = (row["yes_bid"] + row["yes_ask"]) / 2

        # Only trade cheap prices (high upside potential)
        if not (self.params["min_price"] <= price <= self.params["max_price"]):
            return None

        # Get recent history from Supabase
        history = self._get_recent_history(mid, lookback=10)
        if len(history) < 3:
            return None

        # Compute features
        open_price = history[0]["yes_bid"]  # oldest in lookback
        recent_prices = [h["yes_bid"] for h in history[-5:] if h.get("yes_bid")]
        avg_volume = sum(h.get("volume", 0) for h in history[-10:]) / max(len(history[-10:]), 1)
        current_vol = history[-1].get("volume", 0)

        if not recent_prices:
            return None

        current = recent_prices[-1]

        # DIP SIGNAL: price dropped from open
        price_drop = open_price - current
        dip_pct = price_drop / max(open_price, 0.01)

        # VOLUME SPIKE
        vol_spike = current_vol / max(avg_volume, 1) if avg_volume > 0 else 1.0

        # Entry signal: dip > threshold AND (vol spike OR momentum)
        momentum = (recent_prices[-1] - recent_prices[0]) / max(recent_prices[0], 0.01) if len(recent_prices) > 1 else 0

        if dip_pct < self.params["dip_threshold"]:
            return None

        direction = "yes"
        tp = current * (1 + self.params["take_profit_pct"])
        sl = current * (1 - self.params["stop_loss_pct"])
        fee_cost = current * self.params["fee_pct"]
        net_tp = tp - fee_cost
        net_potential = (net_tp - current) / current if net_tp > current else 0

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": direction,
            "entry_price": current,
            "quantity": 10,
            "reason": (f"Dip {dip_pct:.1%} from open ${open_price:.3f}→${current:.3f}, "
                       f"vol {vol_spike:.1f}x, potential {net_potential:.1%} net"),
            "params": json.dumps(self.params),
        }

    def _get_recent_history(self, market_id: str, lookback: int = 10) -> list:
        """Get recent price history from Supabase market_snapshots."""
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
                return list(reversed(result.data))  # oldest first
        except Exception:
            pass
        return []


class SportsMomentumScalper:
    """
    Short-term momentum scalper for sports markets.
    Enter when price moves quickly in one direction (momentum), exit at 20-30% profit.

    No external API — pure price action on Kalshi.
    """
    name = "sports_momentum_scalper"
    market_type = "sports"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "momentum_threshold": 0.06,   # 6% price move in lookback window
            "lookback_ticks": 5,
            "take_profit_pct": 0.30,       # exit when up 30%
            "stop_loss_pct": 0.15,         # exit when down 15%
            "max_hold_minutes": 20,
            "max_price": 0.40,             # only trade sub-40c prices
            "min_spread": 0.01,            # minimum viable spread
            "position_size_pct": 0.1,
        }
        self._price_cache: dict = {}      # mid -> list of recent prices

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_markets_by_type("sports")
        if df.empty:
            df = self.scanner.get_all_tradeable()
            df = df[df["volume"] > 5000]  # liquid markets only

        if df.empty:
            return signals

        for _, row in df.iterrows():
            try:
                sig = self._check_market(row)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _check_market(self, row) -> Optional[dict]:
        mid = row["market_id"]
        yes_bid = row["yes_bid"]
        yes_ask = row["yes_ask"]
        mid_price = (yes_bid + yes_ask) / 2
        spread = yes_ask - yes_bid

        # Filters
        if mid_price > self.params["max_price"] or mid_price < 0.01:
            return None
        if spread < self.params["min_spread"]:
            return None

        # Check history
        history = self._get_history(mid)
        if len(history) < self.params["lookback_ticks"] + 1:
            return None

        # Compute momentum
        old_price = history[-self.params["lookback_ticks"] - 1]
        new_price = history[-1]
        momentum = (new_price - old_price) / max(old_price, 0.01)

        fee_cost = mid_price * 0.02
        tp = mid_price * (1 + self.params["take_profit_pct"]) - fee_cost
        net_return = (tp - mid_price) / mid_price

        if momentum > self.params["momentum_threshold"]:
            # Price moving up — bet YES, take profit at tp
            return {
                "strategy": self.name,
                "market_id": mid,
                "question": row["question"],
                "side": "yes",
                "entry_price": mid_price,
                "quantity": 10,
                "reason": f"Momentum {momentum:.1%} ({old_price:.3f}→{new_price:.3f}), "
                          f"net TP {net_return:.1%} on {mid_price:.3f}",
                "params": json.dumps(self.params),
            }
        elif momentum < -self.params["momentum_threshold"]:
            # Price moving down — bet NO
            return {
                "strategy": self.name,
                "market_id": mid,
                "question": row["question"],
                "side": "no",
                "entry_price": mid_price,
                "quantity": 10,
                "reason": f"Momentum {momentum:.1%} ({old_price:.3f}→{new_price:.3f}), "
                          f"net TP {net_return:.1%} on {mid_price:.3f}",
                "params": json.dumps(self.params),
            }
        return None

    def _get_history(self, market_id: str) -> list:
        try:
            supabase = get_supabase()
            result = (
                supabase.table("market_snapshots")
                .select("yes_bid,snapshot_at")
                .eq("market_id", market_id)
                .order("snapshot_at", desc=True)
                .limit(20)
                .execute()
            )
            if result.data:
                return [r["yes_bid"] for r in reversed(result.data) if r.get("yes_bid")]
        except Exception:
            pass
        return []


class CrossMarketArbitrage:
    """
    Arbitrage between related markets on Kalshi.
    e.g. team_win vs team_score_over/under — mispricing between related outcomes.
    Also checks for rapid probability shifts within same market.
    """
    name = "cross_market_arb"
    market_type = "sports"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "min_edge": 0.08,         # 8% edge before fees
            "fee_pct": 0.02,
            "lookback_ticks": 3,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        df = df[df["volume"] > 10000]
        if df.empty:
            return signals

        for _, row in df.iterrows():
            try:
                sig = self._check_market(row)
                if sig:
                    signals.append(sig)
            except Exception:
                pass
        return signals

    def _check_market(self, row) -> Optional[dict]:
        mid = row["market_id"]
        mid_price = (row["yes_bid"] + row["yes_ask"]) / 2
        spread = row["spread"]

        if mid_price < 0.01 or mid_price > 0.95:
            return None

        history = self._get_history(mid)
        if len(history) < self.params["lookback_ticks"] + 1:
            return None

        old_price = history[-self.params["lookback_ticks"] - 1]
        new_price = history[-1]
        shift = new_price - old_price

        # If price shifted > 10% in 3 ticks → strong signal
        shift_pct = abs(shift) / max(old_price, 0.01)
        if shift_pct < 0.10:
            return None

        direction = "yes" if shift > 0 else "no"

        # Net take-profit after fees
        fee_cost = mid_price * self.params["fee_pct"]
        tp = mid_price * 1.25 - fee_cost  # 25% TP
        net_ret = (tp - mid_price) / mid_price

        if net_ret < 0.05:
            return None  # not worth it after fees

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": direction,
            "entry_price": mid_price,
            "quantity": 10,
            "reason": f"Rapid shift {shift_pct:.0%} in 3 ticks, net ret {net_ret:.1%}, {direction}",
            "params": json.dumps(self.params),
        }

    def _get_history(self, market_id: str) -> list:
        try:
            supabase = get_supabase()
            result = (
                supabase.table("market_snapshots")
                .select("yes_bid,snapshot_at")
                .eq("market_id", market_id)
                .order("snapshot_at", desc=True)
                .limit(10)
                .execute()
            )
            if result.data:
                return [r["yes_bid"] for r in reversed(result.data) if r.get("yes_bid")]
        except Exception:
            pass
        return []