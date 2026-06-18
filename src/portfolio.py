"""
Portfolio tracker — manages positions, exposure limits, and P&L.
All in paper mode.
"""
import time
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime, timedelta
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
        trade_value = entry_price * quantity
        if not self.check_risk(trade_value):
            print(f"  🛑 Risk rejected: trade value ${trade_value:.2f}")
            return None

        pos = Position(
            trade_id=trade_id,
            market_id=market_id,
            side=side,
            entry_price=entry_price,
            quantity=quantity,
            entry_time=datetime.utcnow(),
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
                pos.close_time = datetime.utcnow()

                # Calculate P&L
                if pos.side == "yes":
                    # If YES wins: profit = (1 - entry_price) * quantity
                    # If NO wins: loss = entry_price * quantity
                    # For simplicity, use close_price as settlement proxy
                    pos.realized_pnl = (close_price - pos.entry_price) * pos.quantity
                else:
                    pos.realized_pnl = (pos.entry_price - close_price) * pos.quantity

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