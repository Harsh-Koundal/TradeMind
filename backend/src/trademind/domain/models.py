"""Typed immutable Pydantic v2 domain models for TradeMind AI Phase 0."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from trademind.domain.enums import (
    AssetClass,
    Currency,
    ExecutionMode,
    OrderSide,
    OrderStatus,
    OrderType,
)
from trademind.domain.money import MoneyAmount, Quantity


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class DomainModel(BaseModel):
    """Base configuration for all domain models."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        from_attributes=True,
        str_strip_whitespace=True,
    )


class Instrument(DomainModel):
    """Tradable equity/ETF reference instrument metadata."""

    id: UUID
    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=255)
    asset_class: AssetClass = AssetClass.EQUITY
    currency: Currency = Currency.USD
    is_active: bool = True
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("symbol", "exchange")
    @classmethod
    def _uppercase_identifier(cls, value: str) -> str:
        return value.upper()


class PaperAccount(DomainModel):
    """Single-user simulated paper trading account (PAPER mode only)."""

    id: UUID
    name: str = Field(min_length=1, max_length=120)
    execution_mode: Literal[ExecutionMode.PAPER] = ExecutionMode.PAPER
    base_currency: Currency = Currency.USD
    initial_cash_balance: MoneyAmount
    cash_balance: MoneyAmount
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("initial_cash_balance", "cash_balance")
    @classmethod
    def _non_negative_balance(cls, value: Decimal) -> Decimal:
        if value < Decimal("0"):
            raise ValueError("Paper account balance must not be negative.")
        return value


class PaperPosition(DomainModel):
    """Current paper holding for a single instrument."""

    id: UUID
    account_id: UUID
    instrument_id: UUID
    quantity: Quantity
    average_cost: MoneyAmount
    currency: Currency
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("quantity", "average_cost")
    @classmethod
    def _non_negative(cls, value: Decimal) -> Decimal:
        if value < Decimal("0"):
            raise ValueError("Position quantity and average cost must not be negative.")
        return value


class PaperOrder(DomainModel):
    """Paper order record schema (execution engine is intentionally NOT in Phase 0)."""

    id: UUID
    account_id: UUID
    instrument_id: UUID
    client_order_id: str = Field(min_length=1, max_length=64)
    execution_mode: Literal[ExecutionMode.PAPER] = ExecutionMode.PAPER
    side: OrderSide
    order_type: OrderType
    status: OrderStatus = OrderStatus.PENDING
    quantity: Quantity
    limit_price: MoneyAmount | None = None
    currency: Currency
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("quantity")
    @classmethod
    def _positive_quantity(cls, value: Decimal) -> Decimal:
        if value <= Decimal("0"):
            raise ValueError("Order quantity must be strictly positive.")
        return value

    @model_validator(mode="after")
    def _validate_limit_price(self) -> "PaperOrder":
        if self.order_type == OrderType.LIMIT:
            if self.limit_price is None or self.limit_price <= Decimal("0"):
                raise ValueError("LIMIT orders require a strictly positive limit_price.")
        elif self.limit_price is not None:
            raise ValueError("MARKET orders must not specify a limit_price.")
        return self


class PaperFill(DomainModel):
    """Simulated fill record for a paper order."""

    id: UUID
    order_id: UUID
    quantity: Quantity
    price: MoneyAmount
    commission: MoneyAmount = Decimal("0.0000")
    currency: Currency
    filled_at: datetime = Field(default_factory=utc_now)

    @field_validator("quantity", "price")
    @classmethod
    def _strictly_positive(cls, value: Decimal) -> Decimal:
        if value <= Decimal("0"):
            raise ValueError("Fill quantity and price must be strictly positive.")
        return value

    @field_validator("commission")
    @classmethod
    def _non_negative_commission(cls, value: Decimal) -> Decimal:
        if value < Decimal("0"):
            raise ValueError("Fill commission must not be negative.")
        return value


class ComponentCheck(DomainModel):
    """Individual readiness check result."""

    status: Literal["ok", "unavailable", "pending"]
    detail: str


class HealthResponse(DomainModel):
    """Liveness endpoint response."""

    status: Literal["ok"] = "ok"
    app_name: str
    version: str
    environment: str
    execution_mode: Literal[ExecutionMode.PAPER] = ExecutionMode.PAPER
    timestamp: datetime = Field(default_factory=utc_now)


class ReadinessResponse(DomainModel):
    """Readiness endpoint response."""

    status: Literal["ready", "not_ready"]
    execution_mode: Literal[ExecutionMode.PAPER] = ExecutionMode.PAPER
    timestamp: datetime = Field(default_factory=utc_now)
    checks: dict[str, ComponentCheck]


class PlatformCapabilities(DomainModel):
    """Explicit feature flags showing what is enabled in the current phase."""

    paper_mode_only: Literal[True] = True
    localhost_only_default: bool = True
    market_data: Literal[True] = True
    strategies: Literal[True] = True
    ai_research: Literal[True] = True
    automation: Literal[True] = True
    broker_execution: Literal[False] = False
    live_trading: Literal[False] = False


class SystemInfoResponse(DomainModel):
    """System metadata returned to the frontend shell."""

    app_name: str
    version: str
    environment: str
    phase: str = "Phase 11 — Personal Paper Handoff"
    execution_mode: Literal[ExecutionMode.PAPER] = ExecutionMode.PAPER
    supported_execution_modes: list[ExecutionMode] = Field(
        default_factory=lambda: [ExecutionMode.PAPER]
    )
    default_base_currency: Currency
    localhost_only: bool
    capabilities: PlatformCapabilities
    timestamp: datetime = Field(default_factory=utc_now)
