"""Deterministic execution against a single stored quote. No external I/O."""

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal

from trademind.domain.money import MONEY_SCALE


@dataclass(frozen=True)
class PaperExecutionAdapter:
    fee_bps: int
    spread_bps: int
    slippage_bps: int
    lots_per_event: int

    def price(self, ltp: Decimal, tick: Decimal, buy: bool) -> Decimal:
        impact = Decimal(self.spread_bps + 2 * self.slippage_bps) / 20000
        raw = ltp * (1 + impact if buy else 1 - impact)
        rounding = ROUND_CEILING if buy else ROUND_FLOOR
        return (raw / tick).to_integral_value(rounding=rounding) * tick

    def fee(self, price: Decimal, quantity: Decimal, lot: int) -> Decimal:
        # Per-lot rounding makes reservation and partial execution additive.
        per_lot = (price * lot * self.fee_bps / 10000).quantize(
            MONEY_SCALE, rounding=ROUND_HALF_EVEN
        )
        return per_lot * (quantity / lot)

    def match(
        self,
        *,
        buy: bool,
        ltp: Decimal,
        tick: Decimal,
        lot: int,
        remaining: Decimal,
        limit: Decimal | None,
    ) -> tuple[Decimal, Decimal, Decimal] | None:
        price = self.price(ltp, tick, buy)
        if limit is not None and (price > limit if buy else price < limit):
            return None
        quantity = min(remaining, Decimal(lot * self.lots_per_event))
        return quantity, price, self.fee(price, quantity, lot)
