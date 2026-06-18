"""
Early exit manager — prevents funds from staying locked until settlement.

Core policy:
- Do NOT wait for full settlement unless no liquid exit exists.
- Close YES when current YES bid reaches either:
  1) fee-adjusted take-profit threshold (default +25% ROI after fees), or
  2) high-confidence probability threshold (default >= 95%).
- Close NO when current YES ask drops enough that NO value reaches TP, or YES <= 5%.
- Stop loss and max-hold are enforced to recycle capital.

This is paper-mode: close_position marks positions closed in Supabase; no real order is sent.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from .db import get_supabase
from .kalshi_client import KalshiClient
from .portfolio import Portfolio


FEE_PCT = 0.02
DEFAULT_TAKE_PROFIT_NET = 0.25   # target +25% net ROI after fees
DEFAULT_STOP_LOSS = 0.12         # stop at -12%
DEFAULT_PROB_EXIT = 0.95         # close when probability is effectively resolved
DEFAULT_MAX_HOLD_MIN = 60        # recycle funds; strategies may later override


@dataclass
class ExitDecision:
    should_exit: bool
    reason: str
    close_price: float
    gross_roi: float
    net_roi: float


def _net_roi(side: str, entry_yes_price: float, current_yes_price: float) -> tuple[float, float]:
    """Return gross and fee-adjusted ROI relative to capital paid at entry."""
    entry_yes_price = max(min(float(entry_yes_price), 0.999), 0.001)
    current_yes_price = max(min(float(current_yes_price), 0.999), 0.001)

    if side == "yes":
        capital = entry_yes_price
        gross_profit = current_yes_price - entry_yes_price
    else:
        # Buying NO at implied price (1 - entry_yes_price). Current NO value is (1 - current_yes_price).
        capital = 1.0 - entry_yes_price
        gross_profit = (1.0 - current_yes_price) - (1.0 - entry_yes_price)

    gross_roi = gross_profit / max(capital, 0.001)
    fee = max(gross_profit, 0.0) * FEE_PCT
    net_roi = (gross_profit - fee) / max(capital, 0.001)
    return gross_roi, net_roi


def decide_exit(
    side: str,
    entry_yes_price: float,
    current_yes_bid: float,
    current_yes_ask: float,
    hold_minutes: float,
    take_profit_net: float = DEFAULT_TAKE_PROFIT_NET,
    stop_loss: float = DEFAULT_STOP_LOSS,
    prob_exit: float = DEFAULT_PROB_EXIT,
    max_hold_minutes: float = DEFAULT_MAX_HOLD_MIN,
) -> ExitDecision:
    """Decide whether to exit using executable side of book."""
    # Conservative close price:
    # - YES position exits by selling YES at bid.
    # - NO position exits by effectively selling NO; use YES ask to value NO conservatively.
    current_yes_price = current_yes_bid if side == "yes" else current_yes_ask
    if not current_yes_price:
        current_yes_price = (current_yes_bid + current_yes_ask) / 2

    gross_roi, net_roi = _net_roi(side, entry_yes_price, current_yes_price)

    # Probability-resolved exit: take money off table before settlement.
    if side == "yes" and current_yes_bid >= prob_exit:
        return ExitDecision(True, f"YES probability reached {current_yes_bid:.1%} >= {prob_exit:.0%}", current_yes_bid, gross_roi, net_roi)
    if side == "no" and current_yes_ask <= (1.0 - prob_exit):
        return ExitDecision(True, f"NO probability reached {(1-current_yes_ask):.1%} >= {prob_exit:.0%}", current_yes_ask, gross_roi, net_roi)

    # Take profit after fees.
    if net_roi >= take_profit_net:
        return ExitDecision(True, f"take-profit net ROI {net_roi:.1%} >= {take_profit_net:.0%}", current_yes_price, gross_roi, net_roi)

    # Stop loss.
    if gross_roi <= -stop_loss:
        return ExitDecision(True, f"stop-loss gross ROI {gross_roi:.1%} <= -{stop_loss:.0%}", current_yes_price, gross_roi, net_roi)

    # Max-hold: free capital even if flat/small win/loss.
    if hold_minutes >= max_hold_minutes:
        return ExitDecision(True, f"max-hold {hold_minutes:.0f}m >= {max_hold_minutes:.0f}m", current_yes_price, gross_roi, net_roi)

    return ExitDecision(False, "hold", current_yes_price, gross_roi, net_roi)


def _parse_time(ts: str) -> datetime:
    if not ts:
        return datetime.now(timezone.utc)
    if ts.endswith("Z"):
        ts = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def run_exit_manager() -> dict:
    """Scan all open trades and close any that hit early-exit criteria."""
    supabase = get_supabase()
    client = KalshiClient()
    portfolio = Portfolio()
    portfolio.load_from_db()

    result = supabase.table("trades").select("*").eq("status", "open").execute()
    open_trades = result.data or []
    closed = 0
    checked = 0

    for trade in open_trades:
        checked += 1
        market_id = trade["market_id"]
        try:
            data = client.get_market(market_id)
            market = data.get("market", data)
            yes_bid = float(market.get("yes_bid_dollars", market.get("yes_bid", 0)) or 0)
            yes_ask = float(market.get("yes_ask_dollars", market.get("yes_ask", 0)) or 0)
            if not yes_bid and not yes_ask:
                continue

            opened_at = _parse_time(trade.get("opened_at"))
            hold_min = (datetime.now(timezone.utc) - opened_at).total_seconds() / 60
            decision = decide_exit(
                side=trade["side"],
                entry_yes_price=float(trade["entry_price"]),
                current_yes_bid=yes_bid,
                current_yes_ask=yes_ask,
                hold_minutes=hold_min,
            )
            if decision.should_exit:
                # Portfolio instance loaded DB positions; close by id and update DB.
                pnl = portfolio.close_position(trade["id"], decision.close_price)
                # If the in-memory portfolio did not contain this trade for any reason, update directly.
                if pnl is None:
                    qty = float(trade.get("quantity", 0) or 0)
                    entry_yes = float(trade["entry_price"])
                    capital_per_contract = (1.0 - entry_yes) if trade["side"] == "no" else entry_yes
                    gross = decision.gross_roi * capital_per_contract * qty
                    fee = max(gross, 0.0) * FEE_PCT
                    pnl = gross - fee
                    supabase.table("trades").update({
                        "status": "closed",
                        "settlement_price": decision.close_price,
                        "realized_pnl": pnl,
                        "closed_at": datetime.now(timezone.utc).isoformat(),
                        "hold_minutes": hold_min,
                    }).eq("id", trade["id"]).execute()
                print(f"  ✅ Early exit {trade['id'][:8]} {market_id}: {decision.reason}; P&L ${pnl:.2f}")
                closed += 1
        except Exception as e:
            print(f"  ⚠️  exit-manager error for {market_id}: {e}")

    summary = {"checked": checked, "closed": closed}
    print(f"Exit manager checked {checked}, closed {closed}")
    return summary


if __name__ == "__main__":
    run_exit_manager()
