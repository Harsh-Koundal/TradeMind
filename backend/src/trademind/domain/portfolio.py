"""Virtual portfolio API contracts."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from trademind.domain.money import MoneyAmount, Quantity


class Posting(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: UUID


class CashPosting(Posting):
    kind: Literal["RESERVE_CASH", "RELEASE_CASH"]
    amount: MoneyAmount = Field(gt=0)


class SharePosting(Posting):
    kind: Literal["RESERVE_SHARES", "RELEASE_SHARES"]
    instrument_id: UUID
    quantity: Quantity = Field(gt=0)


class TradePosting(Posting):
    kind: Literal["BUY", "SELL"]
    instrument_id: UUID
    quantity: Quantity = Field(gt=0)
    price: MoneyAmount = Field(gt=0)
    from_reserved: bool = Field(default=False, strict=True)


Transaction = Annotated[CashPosting | SharePosting | TradePosting, Field(discriminator="kind")]


class Entry(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sequence: int
    order_id: UUID | None
    fee: Decimal
    tax: Decimal
    request_id: UUID
    kind: str
    instrument_id: UUID | None
    price: Decimal | None
    cash_delta: Decimal
    reserved_cash_delta: Decimal
    shares_delta: Decimal
    reserved_shares_delta: Decimal
    basis_delta: Decimal
    realized_delta: Decimal
    created_at: datetime


class Holding(BaseModel):
    instrument_id: UUID
    symbol: str
    quantity: Decimal
    reserved_shares: Decimal
    available_shares: Decimal
    average_cost: Decimal
    cost_basis: Decimal
    quote_price: Decimal | None
    quote_fetched_at: datetime | None
    market_value: Decimal
    unrealized_pnl: Decimal


class Portfolio(BaseModel):
    execution_mode: Literal["PAPER"] = "PAPER"
    currency: Literal["INR"] = "INR"
    starting_capital: Decimal
    available_cash: Decimal
    reserved_cash: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    equity: Decimal
    positions: list[Holding]
