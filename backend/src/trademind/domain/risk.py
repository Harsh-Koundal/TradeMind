"""Pure risk policy. All monetary limits are virtual INR."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from trademind.domain.money import MAX_ABS_MONEY


@dataclass(frozen=True)
class RiskLimits:
    gross: Decimal
    symbol: Decimal
    loss: Decimal
    positions: int
    quote_age: timedelta


@dataclass(frozen=True)
class Exposure:
    gross: Decimal
    symbol: Decimal
    positions: int
    pnl: Decimal


@dataclass(frozen=True)
class RiskEngine:
    limits: RiskLimits

    def fresh(self, now: datetime, event: datetime, fetched: datetime, stale: bool) -> bool:
        cutoff = now - self.limits.quote_age
        return not stale and cutoff <= event <= now and cutoff <= fetched <= now

    def check(
        self,
        *,
        stopped: bool,
        buy: bool,
        quantity: Decimal,
        lot: int,
        tick: Decimal,
        limit: Decimal | None,
        cost: Decimal,
        available_cash: Decimal,
        available_shares: Decimal,
        exposure: Exposure | None,
    ) -> str | None:
        if stopped:
            return "KILL_SWITCH"
        if quantity <= 0 or quantity % lot:
            return "INVALID_LOT"
        if limit is not None and (limit <= 0 or limit % tick):
            return "INVALID_TICK"
        if cost <= 0 or cost > MAX_ABS_MONEY:
            return "INVALID_NOTIONAL"
        if not buy:
            return "INSUFFICIENT_SHARES" if quantity > available_shares else None
        if cost > available_cash:
            return "INSUFFICIENT_CASH"
        if exposure is None:
            return "STALE_MARK"
        if exposure.pnl <= -self.limits.loss:
            return "LOSS_LIMIT"
        if exposure.positions > self.limits.positions:
            return "POSITION_LIMIT"
        if exposure.gross + cost > self.limits.gross:
            return "GROSS_LIMIT"
        if exposure.symbol + cost > self.limits.symbol:
            return "SYMBOL_LIMIT"
        return None
