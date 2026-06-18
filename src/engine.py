"""
Trading engine — orchestrates scanner → strategies → portfolio → execution.
"""
import time
import uuid
import json
from datetime import datetime, timezone
from typing import Optional
from .kalshi_client import KalshiClient
from .scanner import MarketScanner
from .portfolio import Portfolio
from .strategies import run_all_strategies
from .exit_manager import run_exit_manager


class TradingEngine:
    def __init__(self):
        self.client = KalshiClient()
        self.scanner = MarketScanner(client=self.client)
        self.portfolio = Portfolio()
        self.trades_today = 0
        self._last_snapshot = 0

    def run_cycle(self) -> dict:
        """Run one complete strategy cycle. Returns summary."""
        start = time.time()
        cycle_id = uuid.uuid4().hex[:12]

        print(f"\n🔁 Cycle {cycle_id} | {datetime.now().strftime('%H:%M:%S')}")

        # 1. Snapshot market prices (graceful — API may be down)
        try:
            self._snapshot_markets()
        except Exception as e:
            print(f"  ⚠️  Snapshot skipped: {e}")

        # 2. Early-exit manager: free capital before settlement whenever TP/95%/stop/max-hold triggers.
        try:
            exit_summary = run_exit_manager()
            if exit_summary.get("closed", 0):
                self.portfolio.load_from_db()
        except Exception as e:
            print(f"  ⚠️  Early-exit manager failed: {e}")
            exit_summary = {"checked": 0, "closed": 0}

        # 3. Check for expiring positions as fallback
        try:
            self._check_expirations()
        except Exception as e:
            print(f"  ⚠️  Expiration check failed: {e}")

        # 3. Run strategies
        try:
            signals = run_all_strategies()
        except Exception as e:
            print(f"  ⚠️  Strategy run failed: {e}")
            signals = []
        print(f"  📊 {len(signals)} signals generated")

        # 4. Execute signals
        executed = []
        for sig in signals:
            try:
                ok = self._execute_signal(sig)
                if ok:
                    executed.append(sig)
            except Exception as e:
                print(f"  ⚠️  Signal execution failed for {sig.get('market_id')}: {e}")

        # 5. Log cycle summary
        elapsed = time.time() - start
        summary = {
            "cycle_id": cycle_id,
            "signals": len(signals),
            "executed": len(executed),
            "open_positions": len(self.portfolio.open_positions),
            "closed_early": exit_summary.get("closed", 0),
            "exit_checked": exit_summary.get("checked", 0),
            "total_pnl": self.portfolio.total_realized_pnl,
            "elapsed_s": round(elapsed, 1),
        }
        print(f"  ⏱️  Cycle complete in {elapsed:.1f}s | "
              f"Open: {summary['open_positions']} | P&L: ${summary['total_pnl']:.2f}")

        return summary

    def _snapshot_markets(self) -> int:
        """Store market snapshots to Supabase (throttled to once/5min)."""
        now = time.time()
        if now - self._last_snapshot < 300:
            return 0
        try:
            count = self.scanner.snapshot_all_markets()
            if count > 0:
                print(f"  📸 Snapshotted {count} markets")
            self._last_snapshot = now
            return count
        except Exception as e:
            print(f"  ⚠️  Market snapshot failed: {e}")
            self._last_snapshot = now  # don't retry for another 5min
            return 0

    def _check_expirations(self) -> None:
        """Close positions that have been open too long."""
        max_hold = 60  # minutes; recycle funds instead of waiting for settlement
        now = datetime.now(timezone.utc)
        to_close = []
        for pos in self.portfolio.open_positions:
            entry_time = pos.entry_time
            if entry_time.tzinfo is None:
                entry_time = entry_time.replace(tzinfo=timezone.utc)
            hold_min = (now - entry_time).total_seconds() / 60
            if hold_min > max_hold:
                to_close.append(pos)
        for pos in to_close:
            # Close at conservative executable price.
            ticker = self.client.get_market(pos.market_id)
            market = ticker.get("market", ticker)
            yes_bid = float(market.get("yes_bid_dollars", market.get("yes_bid", 0)) or 0)
            yes_ask = float(market.get("yes_ask_dollars", market.get("yes_ask", 0)) or 0)
            if pos.side == "yes":
                close_price = yes_bid or pos.entry_price
            else:
                close_price = yes_ask or pos.entry_price
            self.portfolio.close_position(pos.trade_id, close_price)

    def _execute_signal(self, sig: dict) -> bool:
        """Execute a strategy signal through the portfolio."""
        trade_id = str(uuid.uuid4())
        market_id = sig["market_id"]
        side = sig["side"]
        entry_price = sig["entry_price"]
        quantity = sig["quantity"]

        trade_value = ((1.0 - entry_price) if side == "no" else entry_price) * quantity
        if not self.portfolio.check_risk(trade_value):
            return False

        # Place paper order
        order = self.client.place_order(market_id, side, entry_price, quantity)
        if not order:
            return False

        # Open position
        pos = self.portfolio.open_position(
            trade_id=trade_id,
            market_id=market_id,
            side=side,
            entry_price=entry_price,
            quantity=quantity,
        )
        if pos:
            self.trades_today += 1
            print(f"  ✅ Opened {side} {quantity}x {market_id} @ ${entry_price:.3f} "
                  f"(signal: {sig['strategy']})")
            return True
        return False


# Singleton
_engine: Optional[TradingEngine] = None


def get_engine() -> TradingEngine:
    global _engine
    if _engine is None:
        _engine = TradingEngine()
        _engine.portfolio.load_from_db()
    return _engine


def run_cycle():
    engine = get_engine()
    return engine.run_cycle()