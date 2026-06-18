"""
Strategy evaluator — checks performance, kills bad strategies, logs metrics.
Called every strategy cycle.
"""
import json
from datetime import datetime, timedelta
from .db import get_supabase


ROLLING_WINDOW = 20   # trades
KILL_WIN_RATE = 0.40  # kill if < 40% win rate over 20 trades
KILL_DRAWDOWN = -30.0  # kill if rolling P&L drops below -30%


def evaluate_strategies():
    supabase = get_supabase()
    print(f"\n📈 Strategy evaluation | {datetime.now().strftime('%H:%M:%S')}")

    # Get all active strategies
    result = supabase.table("strategies").select("*").eq("status", "active").execute()
    if not result.data:
        print("  No active strategies found")
        return

    for strat in result.data:
        strategy_id = strat["id"]
        strategy_name = strat["name"]

        # Get last N closed trades
        trades_result = (
            supabase.table("trades")
            .select("*")
            .eq("strategy_id", strategy_id)
            .eq("status", "closed")
            .order("closed_at", desc=True)
            .limit(ROLLING_WINDOW)
            .execute()
        )

        if not trades_result.data or len(trades_result.data) < 5:
            continue  # need at least 5 trades to evaluate

        trades = trades_result.data
        n = len(trades)
        wins = sum(1 for t in trades if t.get("realized_pnl", 0) > 0)
        win_rate = wins / n
        total_pnl = sum(t.get("realized_pnl", 0) for t in trades)
        avg_hold = sum(t.get("hold_minutes", 0) for t in trades if t.get("hold_minutes")) / max(n, 1)

        print(f"  {strategy_name}: {n} trades, WR {win_rate:.1%}, P&L ${total_pnl:.2f}, "
              f"avg hold {avg_hold:.0f}min")

        # Check kill conditions
        should_kill = False
        reason = ""
        if win_rate < KILL_WIN_RATE and n >= ROLLING_WINDOW:
            should_kill = True
            reason = f"WR {win_rate:.1%} < {KILL_WIN_RATE:.1%}"
        elif total_pnl < KILL_DRAWDOWN:
            should_kill = True
            reason = f"P&L ${total_pnl:.2f} < ${KILL_DRAWDOWN}"

        if should_kill:
            print(f"    🗑️  KILLING {strategy_name}: {reason}")
            supabase.table("strategies").update({"status": "killed"}).eq("id", strategy_id).execute()
        else:
            # Update metrics
            supabase.table("strategies").update({
                "rolling_pnl": total_pnl,
                "rolling_trades": n,
                "win_rate": win_rate,
            }).eq("id", strategy_id).execute()


if __name__ == "__main__":
    evaluate_strategies()