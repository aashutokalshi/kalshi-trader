"""
Settlement processor — checks for settled markets, closes positions, logs P&L.
Runs every 5 minutes via cron.
"""
import time
from datetime import datetime, date
from .kalshi_client import KalshiClient
from .portfolio import Portfolio
from .db import get_supabase


def settle():
    client = KalshiClient()
    portfolio = Portfolio()
    portfolio.load_from_db()
    supabase = get_supabase()

    print(f"\n🏁 Settlement check | {datetime.now().strftime('%H:%M:%S')}")

    closed_count = 0
    total_pnl = 0.0

    for pos in portfolio.open_positions:
        try:
            settlement_price = client.get_settlement_price(pos.market_id)
            if settlement_price is not None:
                pnl = portfolio.close_position(pos.trade_id, settlement_price)
                if pnl is not None:
                    closed_count += 1
                    total_pnl += pnl
        except Exception as e:
            print(f"  ⚠️  Settlement error for {pos.market_id}: {e}")

    # Update daily summary
    if closed_count > 0:
        today = date.today().isoformat()
        for pos in portfolio.closed_positions:
            try:
                supabase.table("daily_summary").upsert({
                    "date": today,
                    "strategy_id": None,
                    "total_trades": 1,
                    "gross_pnl": abs(pos.realized_pnl) if pos.realized_pnl > 0 else 0,
                    "net_pnl": pos.realized_pnl,
                    "win_count": 1 if pos.realized_pnl > 0 else 0,
                    "loss_count": 1 if pos.realized_pnl <= 0 else 0,
                }, on_conlict="date,strategy_id").execute()
            except Exception as e:
                print(f"  ⚠️  Failed to write daily summary: {e}")

        print(f"  ✅ Settled {closed_count} positions, total P&L: ${total_pnl:.2f}")
    else:
        print(f"  ✅ No settlements this cycle")

    return {"closed_count": closed_count, "total_pnl": total_pnl}


if __name__ == "__main__":
    settle()