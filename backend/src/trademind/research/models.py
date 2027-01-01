"""Typed immutable domain models for Phase 2 technical analysis & research signals."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from trademind.domain.enums import CandleInterval


class SignalAction(StrEnum):
    """Research signal candidate direction (never an order instruction)."""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class SignalStatus(StrEnum):
    """Lifecycle status of a research signal candidate."""

    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class ResearchBase(BaseModel):
    """Strict immutable base model for research DTOs."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        str_strip_whitespace=True,
    )


class CompletedCandleBar(ResearchBase):
    """Canonical completed OHLCV bar used as deterministic TA engine input."""

    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int = Field(ge=0)


class MACDValue(ResearchBase):
    """MACD line, signal EMA, and histogram values."""

    macd_line: Decimal
    signal_line: Decimal
    histogram: Decimal


class RelativeStrengthValue(ResearchBase):
    """Symbol relative strength compared against a completed benchmark series."""

    benchmark_symbol: str
    lookback_periods: int
    aligned_bars: int
    price_ratio: Decimal
    symbol_return_pct: Decimal
    benchmark_return_pct: Decimal
    excess_return_pct: Decimal


class VolumeMetrics(ResearchBase):
    """Volume moving average, relative volume ratio, and OBV."""

    current_volume: int
    volume_sma: Decimal | None = None
    relative_volume: Decimal | None = None
    obv: int


class IndicatorSnapshot(ResearchBase):
    """Complete deterministic indicator snapshot evaluated strictly on completed candles."""

    symbol: str
    exchange: str
    interval: CandleInterval
    as_of_utc: datetime
    last_candle_open_time: datetime | None = None
    last_candle_close_time: datetime | None = None
    completed_candle_count: int = Field(ge=0)
    excluded_incomplete_count: int = Field(default=0, ge=0)
    last_close: Decimal | None = None
    sma_fast: Decimal | None = None
    sma_slow: Decimal | None = None
    ema_fast: Decimal | None = None
    ema_slow: Decimal | None = None
    rsi: Decimal | None = None
    macd: MACDValue | None = None
    atr: Decimal | None = None
    volatility_annualized: Decimal | None = None
    momentum_abs: Decimal | None = None
    momentum_pct: Decimal | None = None
    volume: VolumeMetrics | None = None
    relative_strength: RelativeStrengthValue | None = None
    missing_indicators: list[str] = Field(default_factory=list)


class ExplanationFactor(ResearchBase):
    """Single auditable rule/evidence factor contributing to a signal decision."""

    name: str
    observed: str
    condition: str
    passed: bool
    weight: str = "neutral"  # "bullish" | "bearish" | "neutral" | "guard"


class MissingDataDetail(ResearchBase):
    """Structured explanation of missing or insufficient historical data."""

    field: str
    required: str
    available: str
    message: str


class SignalCandidate(ResearchBase):
    """Structured research candidate (BUY/SELL/HOLD) with full explanation & expiry."""

    id: UUID | None = None
    symbol: str
    exchange: str
    interval: CandleInterval
    strategy_id: str
    strategy_version: str
    config_hash: str
    is_experimental: Literal[True] = True
    action: SignalAction
    status: SignalStatus
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    summary: str
    factors: list[ExplanationFactor] = Field(default_factory=list)
    missing_data: list[MissingDataDetail] = Field(default_factory=list)
    as_of_utc: datetime
    candle_open_time: datetime | None = None
    candle_close_time: datetime | None = None
    expires_at: datetime | None = None
    reference_close: Decimal | None = None
    atr_at_signal: Decimal | None = None
    indicators: IndicatorSnapshot
    order_execution_enabled: Literal[False] = False


class StrategyMetadata(ResearchBase):
    """Descriptive metadata for a registered versioned research strategy."""

    strategy_id: str
    version: str
    name: str
    description: str
    is_experimental: Literal[True] = True
    default_params: dict[str, object]
    config_hash: str


class ScreenCriteria(ResearchBase):
    """Configurable technical screening filters applied strictly to completed candles."""

    min_completed_candles: int = Field(default=30, ge=1, le=2000)
    min_close: Decimal | None = Field(default=None, gt=Decimal("0"))
    max_close: Decimal | None = Field(default=None, gt=Decimal("0"))
    min_volume_sma: Decimal | None = Field(default=None, ge=Decimal("0"))
    min_relative_volume: Decimal | None = Field(default=None, ge=Decimal("0"))
    min_rsi: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    max_rsi: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    min_momentum_pct: Decimal | None = None
    max_volatility_annualized: Decimal | None = Field(default=None, ge=Decimal("0"))
    min_rs_excess_return_pct: Decimal | None = None
    require_above_ema_slow: bool = False
    require_ema_fast_above_slow: bool = False
    require_positive_macd_histogram: bool = False
    allowed_actions: list[SignalAction] | None = None


class ScreenMatchItem(ResearchBase):
    """Screened symbol meeting all criteria (or skipped with explicit reason)."""

    symbol: str
    exchange: str
    matched: bool
    skipped: bool = False
    skip_reason: str | None = None
    failed_criteria: list[str] = Field(default_factory=list)
    score: Decimal = Field(default=Decimal("0.00"))
    indicators: IndicatorSnapshot | None = None
    candidate: SignalCandidate | None = None
