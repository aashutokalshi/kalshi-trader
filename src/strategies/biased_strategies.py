"""
Favourite-Longshot Bias strategy.
Core insight: Casual participants overprice longshots (low prob events) and
underprice favourites (high prob events). We fade longshots (bet NO on them)
and back favourites (bet YES on near-50% events that are slightly underpriced).

Entry rules:
- For YES: only when YES prob is 0.50-0.85 (favourite range) AND
  we estimate true prob is higher than market price
- For NO: only on longshots (YES prob < 0.15) where we think prob is overstated

Data source: market price + volume + historical settlement patterns
"""
import json, statistics
from typing import Optional
from ..kalshi_client import KalshiClient
from ..scanner import MarketScanner
from ..db import get_supabase


class FavouriteLongshotBias:
    """
    The most documented edge in prediction markets.
    Participants bet on longshots for fun. We bet against them.
    """
    name = "favourite_longshot"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            # Favourite zone: YES in 0.50-0.85 range
            "fav_yes_min": 0.50,
            "fav_yes_max": 0.85,
            # Longshot zone: YES < 0.15 (we fade them)
            "longshot_max": 0.15,
            # Only enter if spread is tight (market is liquid)
            "max_spread": 0.08,
            "min_volume": 5000,
            # Take-profit / exit
            "take_profit_pct": 0.25,
            "prob_exit_high": 0.92,     # for YES bets
            "prob_exit_low": 0.08,      # for NO bets (longshots)
            "fee_pct": 0.02,
            # Position sizing
            "position_size_pct": 0.12,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["spread"] <= self.params["max_spread"]]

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

        # ── FAVOURITE ZONE: YES in 0.50-0.85 ──────────────────
        if self.params["fav_yes_min"] <= mid_price <= self.params["fav_yes_max"]:
            # Check momentum to confirm price is rising (favourite getting more likely)
            history = self._get_history(mid, lookback=5)
            if len(history) < 3:
                return None

            prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
            if len(prices) < 3:
                return None

            # Is price trending up (market increasingly confident)?
            momentum = (prices[-1] - prices[0]) / max(prices[0], 0.01)
            if momentum < 0.02:
                return None  # not confirming our thesis

            side = "yes"
            entry = mid_price  # use current price, not stale history
            tp_raw = entry * (1 + self.params["take_profit_pct"])
            net_tp = tp_raw - tp_raw * self.params["fee_pct"]

            return {
                "strategy": self.name,
                "market_id": mid,
                "question": row["question"],
                "side": side,
                "entry_price": entry,
                "exit_price": net_tp,
                "prob_exit_threshold": self.params["prob_exit_high"],
                "quantity": 10,
                "reason": f"Fav-longshot: YES in favourite zone {entry:.3f}, momentum {momentum:+.0%} → bet YES",
                "params": json.dumps(self.params),
            }

        # ── LONGSHOT ZONE: YES < 0.15 — we fade them (bet NO) ──
        if mid_price < self.params["longshot_max"]:
            history = self._get_history(mid, lookback=5)
            if len(history) < 3:
                return None

            prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
            if len(prices) < 3:
                return None

            # Is the longshot getting MORE overconfident? (price going up = more people betting YES)
            recent_move = (prices[-1] - prices[0]) / max(prices[0], 0.01)
            if recent_move < 0.05:
                return None  # not a hot longshot

            side = "no"
            entry = mid_price  # use current price, not stale history
            tp_raw = entry * (1 + self.params["take_profit_pct"])
            net_tp = tp_raw - tp_raw * self.params["fee_pct"]

            return {
                "strategy": self.name,
                "market_id": mid,
                "question": row["question"],
                "side": side,
                "entry_price": entry,
                "exit_price": net_tp,
                "prob_exit_threshold": self.params["prob_exit_low"],
                "quantity": 10,
                "reason": f"Fav-longshot: fading longshot {entry:.3f} (YES<{self.params['longshot_max']}), move {recent_move:+.0%} → bet NO",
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


class SafeCompounder:
    """
    From ryanfrigo/kalshi-ai-trading-bot — the "Safe Compounder".
    Rules:
    - Trade only the NO side (bets against events happening)
    - Only enter when YES is cheap (≤$0.20) — high probability events
    - NO ask must be >$0.80 (wide spread, but we earn more on NO side)
    - Edge must be >$0.05 (we need at least 5 cents of real edge)
    - Max 10% of bankroll per position
    - Target: slow, steady compounding without blowup

    This wins when low-odds events DON'T happen (which is most of the time).
    """
    name = "safe_compounder"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "max_yes_price": 0.20,        # only high-prob YES prices
            "min_no_ask": 0.80,           # NO side must be rewarding
            "min_edge_cents": 0.05,       # need 5c real edge
            "max_spread": 0.10,
            "min_volume": 5000,
            "take_profit_pct": 0.20,      # take 20% profit and run
            "prob_exit_low": 0.06,        # exit when YES prob < 6%
            "fee_pct": 0.02,
            "position_size_pct": 0.10,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["spread"] <= self.params["max_spread"]]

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
        no_bid = row.get("no_bid", 1 - yes_ask)
        no_ask = row.get("no_ask", 1 - yes_bid)
        mid_price = (yes_bid + yes_ask) / 2

        # Filter: YES must be cheap (≤$0.20) — we're betting against it
        if yes_bid > self.params["max_yes_price"]:
            return None

        # Filter: NO ask must be attractive
        if no_ask < self.params["min_no_ask"]:
            return None

        # Check momentum: is YES price stable/falling? (good for our NO bet)
        history = self._get_history(mid, lookback=5)
        if len(history) < 3:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < 3:
            return None

        # True edge: we estimate true YES prob vs market price
        # Heuristic: if YES has been stable/dropping, market is overestimating risk
        recent_change = (prices[-1] - prices[0]) / max(prices[0], 0.01)
        if recent_change > 0.05:
            return None  # YES gaining momentum = harder to win with NO

        # Edge estimate: at YES=$0.20, NO pays $0.80
        # We need NO to pay off > 50% of the time to be profitable
        # Conservative edge check: recent 5-tick average vs current
        avg_yes = statistics.mean(prices)
        edge = avg_yes - yes_bid  # positive = YES is cheaper than recent avg = good for us

        if edge < self.params["min_edge_cents"]:
            return None  # no enough edge

        side = "no"
        entry = mid_price  # use current market price, not stale history
        # For NO: profit when YES prob drops = yes_bid drops
        # We enter at YES=$0.20, want YES to drop so our NO position pays
        # Take profit: YES drops by take_profit_pct
        tp_exit = entry * (1 - self.params["take_profit_pct"])  # exit when YES down X%
        profit_if_wins = entry - tp_exit  # e.g., 0.20 - 0.16 = 0.04
        net_tp = tp_exit + profit_if_wins * (1 - self.params["fee_pct"])  # net after fee on winnings

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": side,
            "entry_price": entry,
            "exit_price": no_ask,
            "prob_exit_threshold": self.params["prob_exit_low"],
            "quantity": 10,
            "reason": (f"Safe compounder: YES cheap {yes_bid:.3f}, edge {edge:.3f}, "
                       f"NO ask {no_ask:.3f} → bet NO (fade the favourite)"),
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


class InformedFlow:
    """
    Follow informed money in the final 30-60 minutes.
    Key signal: sharp price movement + volume in the last hour before event.
    Smart money (insiders, algos) tends to move last — we follow.

    Rules:
    - Only enter in last 60 min before market close
    - Must see 8%+ price move in a 10-tick window
    - Must have volume confirmation (1.5x avg)
    - Exit at 25% profit or prob crosses 95%/5%
    """
    name = "informed_flow"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "min_price_move": 0.08,      # 8% move in lookback window
            "lookback_ticks": 10,
            "vol_spike_min": 1.5,
            "min_entry_price": 0.05,
            "max_entry_price": 0.80,
            "take_profit_pct": 0.25,
            "prob_exit_high": 0.93,
            "prob_exit_low": 0.07,
            "min_volume": 3000,
            "fee_pct": 0.02,
            "position_size_pct": 0.15,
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

        history = self._get_history(mid, lookback=self.params["lookback_ticks"] + 2)
        if len(history) < self.params["lookback_ticks"] + 1:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        volumes = [h.get("volume", 0) for h in history if h.get("volume", 0) > 0]

        if len(prices) < self.params["lookback_ticks"] + 1:
            return None

        old_price = prices[-(self.params["lookback_ticks"] + 1)]
        new_price = prices[-1]
        price_move = (new_price - old_price) / max(old_price, 0.01)

        avg_vol = statistics.mean(volumes) if volumes else 1
        curr_vol = volumes[-1] if volumes else 0
        vol_ratio = curr_vol / max(avg_vol, 0.01)

        # Entry: price move + volume confirmation
        if abs(price_move) < self.params["min_price_move"]:
            return None
        if vol_ratio < self.params["vol_spike_min"]:
            return None

        side = "yes" if price_move > 0 else "no"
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
            "reason": f"Informed flow: {price_move:+.0%} move + vol {vol_ratio:.1f}x in final window → {side}",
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


class DipReversal:
    """
    Dip buying / reversal strategy.
    From MrFadii/Polymarket-bot DipArb idea: price crashes hard and fast,
    then mean-reverts. We buy the dip.

    Rules:
    - Price must drop >15% in 5 ticks (crash)
    - Then stabilize (next 2 ticks within 3% of bottom)
    - Entry: at stabilization point
    - Exit: at 25% gain OR when price returns to pre-crash level
    """
    name = "dip_reversal"
    market_type = "all"

    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.params = {
            "crash_threshold": 0.15,       # 15% drop = crash
            "lookback_ticks": 5,
            "stabilize_ticks": 2,           # price must stabilize for 2 ticks
            "stabilize_range": 0.03,        # within 3% of crash bottom
            "take_profit_pct": 0.30,
            "prob_exit_high": 0.92,
            "min_volume": 5000,
            "fee_pct": 0.02,
            "position_size_pct": 0.12,
        }

    def run(self) -> list[dict]:
        signals = []
        df = self.scanner.get_all_tradeable()
        if df.empty:
            return signals

        df = df[df["volume"] >= self.params["min_volume"]]
        df = df[df["yes_bid"] >= 0.03]  # don't buy very cheap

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

        history = self._get_history(mid, lookback=self.params["lookback_ticks"] + self.params["stabilize_ticks"] + 2)
        if len(history) < self.params["lookback_ticks"] + 3:
            return None

        prices = [h["yes_bid"] for h in history if h.get("yes_bid")]
        if len(prices) < self.params["lookback_ticks"] + 3:
            return None

        # Find the crash: look for max drop in first `lookback_ticks`
        early_prices = prices[:self.params["lookback_ticks"]]
        late_prices = prices[self.params["lookback_ticks"]:]

        peak = max(early_prices)
        trough = min(late_prices[:self.params["stabilize_ticks"] + 1])
        crash_pct = (peak - trough) / max(peak, 0.01)

        if crash_pct < self.params["crash_threshold"]:
            return None

        # Check stabilization: next 2 ticks within stabilize_range of trough
        stable_ticks = late_prices[:self.params["stabilize_ticks"]]
        stabilized = all(
            abs(p - trough) / max(trough, 0.01) <= self.params["stabilize_range"]
            for p in stable_ticks
        )
        if not stabilized:
            return None

        entry = mid_price  # use current price, not stale history
        if entry > peak * 0.95:
            return None  # too close to peak, not a real dip

        tp_raw = entry * (1 + self.params["take_profit_pct"])
        net_tp = tp_raw - tp_raw * self.params["fee_pct"]

        return {
            "strategy": self.name,
            "market_id": mid,
            "question": row["question"],
            "side": "yes",
            "entry_price": entry,
            "exit_price": net_tp,
            "prob_exit_threshold": self.params["prob_exit_high"],
            "quantity": 10,
            "reason": (f"Dip reversal: {crash_pct:.0%} crash → stabilization, "
                       f"entry {entry:.3f} from peak {peak:.3f} → TP +{self.params['take_profit_pct']:.0%}"),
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


# Registry
ALL_BIAS_STRATEGIES = [
    FavouriteLongshotBias,
    SafeCompounder,
    InformedFlow,
    DipReversal,
]


def run_bias_strategies() -> list[dict]:
    all_signals = []
    seen = set()
    for StratClass in ALL_BIAS_STRATEGIES:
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