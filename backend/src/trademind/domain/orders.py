"""Local paper order contracts."""

from datetime import datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from trademind.domain.enums import OrderSide, OrderType
from trademind.domain.money import MoneyAmount, Quantity, parse_money_amount, parse_quantity


class OrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_order_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,64}$")
    instrument_id: UUID
    side: OrderSide
    order_type: OrderType
    quantity: Quantity = Field(gt=0)
    limit_price: MoneyAmount | None = Field(default=None, gt=0)
    expires_at: AwareDatetime | None = None

    @field_validator("quantity", mode="before")
    @classmethod
    def exact_quantity(cls, value: object) -> Decimal:
        quantity = parse_quantity(value)
        if quantity != Decimal(str(value).strip()):
            raise ValueError("Quantity exceeds supported precision.")
        return quantity

    @field_validator("limit_price", mode="before")
    @classmethod
    def exact_price(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        price = parse_money_amount(value)
        if price != Decimal(str(value).strip()):
            raise ValueError("Limit exceeds supported precision.")
        return price

    @model_validator(mode="after")
    def validate_type(self) -> Self:
        if (self.order_type == "LIMIT") != (self.limit_price is not None):
            raise ValueError("Only LIMIT orders require a limit price.")
        return self


class OrderView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    client_order_id: str
    execution_mode: Literal["PAPER"]
    currency: Literal["INR"]
    instrument_id: UUID
    side: OrderSide
    order_type: OrderType
    limit_price: Decimal | None
    quantity: Decimal
    filled_quantity: Decimal
    reserved_cash: Decimal
    reserved_shares: Decimal
    status: Literal["PENDING", "PARTIALLY_FILLED", "FILLED", "CANCELLED", "EXPIRED", "REJECTED"]
    closed_reason: str | None
    created_at: datetime
    expires_at: datetime


class FillView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    order_id: UUID
    quote_id: UUID
    quantity: Decimal
    price: Decimal
    commission: Decimal
    filled_at: datetime


class KillSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
