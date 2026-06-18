"""
Portfolio tracker — manages positions, exposure limits, and P&L.
All in paper mode.
"""
import time
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime, timedelta, timezone
from .config import cfg
from .db import get_supabase


@dataclass
class Position:
    trade_id: str
    market_id: str
    side: str          # yes / no
    entry_price: float
    quantity: int
    entry_time: datetime
    realized_pnl: float = 0.0
    status: str = "open"   # open / closed
    close_price: Optional[float] = None
    close_time: Optional[datetime] = None

    @property
    def entry_value(self) -> float:
        if self.side == "no":
            return (1.0 - self.entry_price) * self.quantity
        return self.entry_price * self.quantity

    @property
    def hold_minutes(self) -> Optional[float]:
        if self.close_time and self.status == "closed":
            return (self.close_time - self.entry_time).total_seconds() / 60
        return None


class Portfolio:
    BANKROLL = 10_000.0  # paper bankroll

    def __init__(self):
        self._positions: list[Position] = []
        self._supabase = None

    def supabase(self):
        if self._supabase is None:
            self._supabase = get_supabase()
        return self._supabase

    @property
    def open_positions(self) -> list[Position]:
        return [p for p in self._positions if p.status == "open"]

    @property
    def closed_positions(self) -> list[Position]:
        return [p for p in self._positions if p.status == "closed"]

    @property
    def total_realized_pnl(self) -> float:
        return sum(p.realized_pnl for p in self.closed_positions)

    @property
    def total_exposure(self) -> float:
        return sum(p.entry_value for p in self.open_positions)

    def check_risk(self, trade_value: float) -> bool:
        """Return True if trade passes risk checks."""
        if len(self.open_positions) >= cfg.MAX_CONCURRENT_TRADES:
            return False
        if self.total_exposure + trade_value > self.BANKROLL * 0.5:
            return False  # max 50% of bankroll deployed at once
        return True

    def open_position(self, trade_id: str, market_id: str, side: str,
                      entry_price: float, quantity: int) -> Optional[Position]:
        trade_value = ((1.0 - entry_price) if side == "no" else entry_price) * quantity
        if not self.check_risk(trade_value):
            print(f"  🛑 Risk rejected: trade value ${trade_value:.2f}")
            return None

        pos = Position(
            trade_id=trade_id,
            market_id=market_id,
            side=side,
            entry_price=entry_price,
            quantity=quantity,
            entry_time=datetime.now(timezone.utc),
        )
        self._positions.append(pos)

        # Log to Supabase
        try:
            self.supabase().table("trades").insert({
                "id": trade_id,
                "market_id": market_id,
                "side": side,
                "entry_price": entry_price,
                "quantity": quantity,
                "entry_value": trade_value,
                "status": "open",
            }).execute()
        except Exception as e:
            print(f"  ⚠️  Failed to log trade to Supabase: {e}")

        return pos

    def close_position(self, trade_id: str, close_price: float) -> Optional[float]:
        for pos in self._positions:
            if pos.trade_id == trade_id and pos.status == "open":
                pos.status = "closed"
                pos.close_price = close_price
                pos.close_time = datetime.now(timezone.utc)

                # Calculate mark-to-market P&L.
                # close_price is the current YES contract value in dollars [0,1].
                # YES position value = close_price; NO position value = 1 - close_price.
                fee_pct = 0.02
                if pos.side == "yes":
                    gross = (close_price - pos.entry_price) * pos.quantity
                else:
                    gross = ((1.0 - close_price) - (1.0 - pos.entry_price)) * pos.quantity
                # Conservative fee model: charge 2% of positive gross profit only.
                fee = gross * fee_pct if gross > 0 else 0.0
                pos.realized_pnl = gross - fee

                # Update Supabase
                try:
                    self.supabase().table("trades").update({
                        "status": "closed",
                        "settlement_price": close_price,
                        "realized_pnl": pos.realized_pnl,
                        "closed_at": pos.close_time.isoformat(),
                        "hold_minutes": pos.hold_minutes,
                    }).eq("id", trade_id).execute()
                except Exception as e:
                    print(f"  ⚠️  Failed to update trade: {e}")

                print(f"  ✅ Closed trade {trade_id[:8]}: P&L ${pos.realized_pnl:.2f}")
                return pos.realized_pnl
        return None

    def mark_to_market(self) -> float:
        """Unrealized P&L across all open positions (using current prices)."""
        unrealized = 0.0
        for pos in self.open_positions:
            # Use entry price as rough current mark for paper
            if pos.side == "yes":
                unrealized += 0  # placeholder until live pricing
        return unrealized

    def load_from_db(self) -> None:
        """Load open positions from Supabase on restart."""
        try:
            self._positions = []
            result = self.supabase().table("trades").select("*").eq("status", "open").execute()
            for row in result.data:
                pos = Position(
                    trade_id=row["id"],
                    market_id=row["market_id"],
                    side=row["side"],
                    entry_price=row["entry_price"],
                    quantity=row["quantity"],
                    entry_time=datetime.fromisoformat(row["opened_at"].replace("Z", "+00:00")),
                    status=row["status"],
                )
                self._positions.append(pos)
            print(f"  📋 Loaded {len(self.open_positions)} open positions from DB")
        except Exception as e:
            print(f"  ⚠️  Failed to load positions: {e}")
    def check_strategy_risk(self, strategy_id: str, trade_value: float, current_drawdown: float = 0.0) -> bool:
        """Per-strategy risk rules: $100 capital, max 4 trades of $20, 25% drawdown kill."""
        if current_drawdown > cfg.MAX_DRAWDOWN:
            print(f"  🛑 Strategy {strategy_id} dropped - 25% drawdown reached")
            return False
        strategy_trades = len([p for p in self.open_positions if getattr(p, 'strategy_id', '') == strategy_id])
        if strategy_trades >= cfg.MAX_TRADES_PER_STRATEGY:
            return False
        if trade_value > cfg.TRADE_SIZE:
            return False
        return True
