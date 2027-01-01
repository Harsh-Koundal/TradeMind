"""Strict domain enumerations for TradeMind AI Phase 0."""

from enum import StrEnum


class ExecutionMode(StrEnum):
    """Supported execution modes.

    TradeMind AI strictly supports PAPER trading only. LIVE/real-money execution
    is intentionally absent from this enum and rejected at config, API, and DB layers.
    """

    PAPER = "PAPER"


class Currency(StrEnum):
    """Supported ISO-4217 account and instrument currencies."""

    USD = "USD"
    INR = "INR"
    EUR = "EUR"
    GBP = "GBP"


class AssetClass(StrEnum):
    """Supported Phase 0 asset classes."""

    EQUITY = "EQUITY"
    ETF = "ETF"


class OrderSide(StrEnum):
    """Paper order direction."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    """Paper order type definitions."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"


class OrderStatus(StrEnum):
    """Paper order lifecycle states."""

    PENDING = "PENDING"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
