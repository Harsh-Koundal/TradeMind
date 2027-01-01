"""Validated replay requests, immutable simulation inputs and performance reporting."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from trademind.domain.enums import CandleInterval
from trademind.domain.money import MoneyAmount
from trademind.research.models import CompletedCandleBar

Bps = Annotated[int, Field(strict=True, ge=0, le=1000)]


class Costs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    fee_bps: Bps = 1
    buy_tax_bps: Bps = 1
    sell_tax_bps: Bps = 1
    spread_bps: Bps = 2
    slippage_bps: Bps = 1


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(default="NSE", min_length=2, max_length=16)
    interval: CandleInterval = CandleInterval.ONE_DAY
    start: AwareDatetime
    end: AwareDatetime
    starting_capital: MoneyAmount | None = Field(default=None, gt=0)
    strategies: dict[str, dict[str, object]] | None = Field(
        default=None, min_length=1, max_length=2
    )
    costs: Costs = Field(default_factory=Costs)
    lots: int = Field(default=1, ge=1, le=1000000, strict=True)

    @model_validator(mode="after")
    def check_range(self) -> Self:
        try:
            self.start = self.start.astimezone(UTC)
            self.end = self.end.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Invalid UTC range.") from exc
        if self.start.year == 1:
            raise ValueError("Start outside supported range.")
        if self.start >= self.end:
            raise ValueError("The start must precede the end.")
        self.symbol = self.symbol.upper()
        self.exchange = self.exchange.upper()
        return self


class StrategySpec(BaseModel):
    version: str
    params: dict[str, object]


class Inputs(BaseModel):
    engine_version: str
    instrument_id: UUID
    symbol: str
    exchange: str
    interval: CandleInterval
    start: datetime
    end: datetime
    provider: str
    capital: Decimal
    lot_size: int
    tick_size: Decimal
    lots: int
    costs: Costs
    gross_limit: Decimal
    symbol_limit: Decimal
    loss_limit: Decimal
    position_limit: int
    strategies: dict[str, StrategySpec]
    bars: list[CompletedCandleBar]
    reference: list[CompletedCandleBar]


class Performance(BaseModel):
    ending_equity: Decimal
    net_return_pct: Decimal
    max_drawdown_pct: Decimal
    turnover_pct: Decimal
    closed_trades: int
    win_rate_pct: Decimal | None
    average_profit: Decimal | None
    average_loss: Decimal | None
    expectancy: Decimal | None
    fees: Decimal
    taxes: Decimal


class Point(BaseModel):
    at: datetime
    equity: Decimal
    signal: str | None = None
    rejected: str | None = None


class Execution(BaseModel):
    at: datetime
    side: Literal["BUY", "SELL"]
    quantity: Decimal
    price: Decimal
    fee: Decimal
    tax: Decimal
    realized_pnl: Decimal


class Outcome(BaseModel):
    account_id: UUID
    metrics: Performance
    curve: list[Point]
    fills: list[Execution]
    excess_vs_cash_pct: Decimal
    excess_vs_hold_pct: Decimal


class Summary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    symbol: str
    fingerprint: str


class Report(Summary):
    inputs: Inputs
    results: dict[str, Outcome]
