"""Canonical market-data Pydantic models and read-only provider interface."""

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from trademind.domain.enums import (
    AssetClass,
    CandleInterval,
    Currency,
    MarketDataProviderName,
)
from trademind.domain.money import MoneyAmount

# Official Angel One SmartAPI max calendar days allowed per single getCandleData call.
INTERVAL_MAX_DAYS_PER_REQUEST: dict[CandleInterval, int] = {
    CandleInterval.ONE_MINUTE: 30,
    CandleInterval.THREE_MINUTE: 60,
    CandleInterval.FIVE_MINUTE: 100,
    CandleInterval.TEN_MINUTE: 100,
    CandleInterval.FIFTEEN_MINUTE: 200,
    CandleInterval.THIRTY_MINUTE: 200,
    CandleInterval.ONE_HOUR: 400,
    CandleInterval.ONE_DAY: 2000,
}

INTERVAL_DURATION_MINUTES: dict[CandleInterval, int] = {
    CandleInterval.ONE_MINUTE: 1,
    CandleInterval.THREE_MINUTE: 3,
    CandleInterval.FIVE_MINUTE: 5,
    CandleInterval.TEN_MINUTE: 10,
    CandleInterval.FIFTEEN_MINUTE: 15,
    CandleInterval.THIRTY_MINUTE: 30,
    CandleInterval.ONE_HOUR: 60,
    CandleInterval.ONE_DAY: 375,  # NSE continuous session: 09:15-15:30 IST (6h 15m)
}


class MarketDataBase(BaseModel):
    """Strict immutable base model for market-data DTOs."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        str_strip_whitespace=True,
    )


class ProviderInstrument(MarketDataBase):
    """Canonical instrument discovery record returned by any MarketDataProvider."""

    provider: MarketDataProviderName
    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=16)
    exchange_segment: str = Field(min_length=1, max_length=16)
    trading_symbol: str = Field(min_length=1, max_length=64)
    provider_token: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    asset_class: AssetClass = AssetClass.EQUITY
    currency: Currency = Currency.INR
    lot_size: int = Field(default=1, ge=1)
    tick_size: MoneyAmount = Decimal("0.0500")
    is_active: bool = True

    @field_validator("symbol", "exchange", "trading_symbol")
    @classmethod
    def _upper_identifier(cls, value: str) -> str:
        return value.upper()


class RawCandle(MarketDataBase):
    """Provider candle before canonical OHLCV validation & deduplication."""

    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=16)
    interval: CandleInterval
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    provider: MarketDataProviderName


class ValidatedCandle(MarketDataBase):
    """Validated canonical OHLCV candle with UTC timestamps and exact Decimals."""

    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=16)
    interval: CandleInterval
    open_time: datetime
    close_time: datetime
    open: MoneyAmount
    high: MoneyAmount
    low: MoneyAmount
    close: MoneyAmount
    volume: int = Field(ge=0)
    provider: MarketDataProviderName


class RawQuote(MarketDataBase):
    """Provider quote snapshot before validation & freshness evaluation."""

    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=16)
    provider: MarketDataProviderName
    ltp: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal | None = None
    volume: int | None = None
    net_change: Decimal | None = None
    percent_change: Decimal | None = None
    source_timestamp: datetime | None = None
    fetched_at: datetime


class ValidatedQuote(MarketDataBase):
    """Validated quote snapshot with exact Decimal values and freshness status."""

    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=16)
    provider: MarketDataProviderName
    ltp: MoneyAmount
    open: MoneyAmount | None = None
    high: MoneyAmount | None = None
    low: MoneyAmount | None = None
    close: MoneyAmount | None = None
    volume: int | None = Field(default=None, ge=0)
    net_change: MoneyAmount | None = None
    percent_change: MoneyAmount | None = None
    source_timestamp: datetime | None = None
    fetched_at: datetime
    is_stale: bool
    freshness_reason: str


class SymbolMappingRequest(MarketDataBase):
    """Symbol/token pair passed to a provider for quote or candle retrieval."""

    symbol: str = Field(min_length=1, max_length=32)
    exchange: str = Field(min_length=1, max_length=16)
    exchange_segment: str = Field(min_length=1, max_length=16)
    provider_token: str = Field(min_length=1, max_length=64)
    trading_symbol: str = Field(min_length=1, max_length=64)


class ProviderMetadata(MarketDataBase):
    """Metadata describing a MarketDataProvider implementation."""

    name: MarketDataProviderName
    display_name: str
    read_only: Literal[True] = True
    requires_credentials: bool
    configured: bool
    supports_instruments: bool = True
    supports_historical_candles: bool = True
    supports_quotes: bool = True


class MarketDataProvider(ABC):
    """Interchangeable, strictly read-only interface for market-data sources."""

    @property
    @abstractmethod
    def name(self) -> MarketDataProviderName:
        """Canonical provider identifier."""

    @abstractmethod
    def get_metadata(self) -> ProviderMetadata:
        """Return non-sensitive metadata and capability status."""

    @abstractmethod
    def discover_instruments(self, *, exchange: str = "NSE") -> list[ProviderInstrument]:
        """Return tradable equity/ETF instrument records for the exchange."""

    @abstractmethod
    def fetch_historical_candles(
        self,
        instrument: SymbolMappingRequest,
        *,
        interval: CandleInterval,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[RawCandle]:
        """Fetch raw OHLCV candles for [start_utc, end_utc]."""

    @abstractmethod
    def fetch_quotes(
        self,
        instruments: list[SymbolMappingRequest],
    ) -> tuple[list[RawQuote], list[str]]:
        """Fetch latest quotes in batch; return (quotes, unfetched_symbols)."""
