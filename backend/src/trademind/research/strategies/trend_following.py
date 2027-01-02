"""Experimental trend-following baseline strategy (v1.0.0 — research only).

Rules evaluated strictly on completed candles (`close_time <= as_of_utc`):
- BUY candidate when:
  1. EMA(fast) > EMA(slow) (bullish trend alignment)
  2. Close > EMA(slow) (price holds above trend baseline)
  3. MACD histogram > 0 (confirming directional expansion)
  4. RSI < rsi_overbought (overheat guard)
- SELL candidate when:
  1. EMA(fast) < EMA(slow) (bearish trend alignment)
  2. Close < EMA(slow) (price below trend baseline)
  3. MACD histogram < 0 (confirming downward expansion)
  4. RSI > rsi_oversold (oversold guard)
- Otherwise: HOLD candidate with explicit factor-by-factor explanation.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import Field, model_validator

from trademind.domain.enums import CandleInterval
from trademind.research.indicators import compute_indicator_snapshot
from trademind.research.models import (
    CompletedCandleBar,
    ExplanationFactor,
    MissingDataDetail,
    SignalAction,
    SignalCandidate,
    SignalStatus,
)
from trademind.research.strategies.base import (
    ResearchStrategy,
    StrategyParams,
    compute_config_hash,
    compute_signal_expiry,
)


class TrendFollowingParams(StrategyParams):
    """Configurable parameters for the experimental trend-following baseline."""

    ema_fast: int = Field(default=9, ge=2, le=100)
    ema_slow: int = Field(default=21, ge=3, le=300)
    macd_fast: int = Field(default=12, ge=2, le=100)
    macd_slow: int = Field(default=26, ge=3, le=300)
    macd_signal: int = Field(default=9, ge=2, le=100)
    rsi_period: int = Field(default=14, ge=2, le=100)
    rsi_overbought: Decimal = Field(default=Decimal("75"), ge=Decimal("50"), le=Decimal("99"))
    rsi_oversold: Decimal = Field(default=Decimal("25"), ge=Decimal("1"), le=Decimal("50"))
    atr_period: int = Field(default=14, ge=2, le=100)
    volatility_period: int = Field(default=20, ge=2, le=252)
    volume_period: int = Field(default=20, ge=2, le=252)

    @model_validator(mode="after")
    def _validate_periods(self) -> "TrendFollowingParams":
        if self.ema_fast >= self.ema_slow:
            raise ValueError("ema_fast must be strictly less than ema_slow.")
        if self.macd_fast >= self.macd_slow:
            raise ValueError("macd_fast must be strictly less than macd_slow.")
        if self.rsi_oversold >= self.rsi_overbought:
            raise ValueError("rsi_oversold must be strictly less than rsi_overbought.")
        return self


class TrendFollowingStrategy(ResearchStrategy):
    """Experimental EMA + MACD trend-following research baseline (v1.0.0)."""

    @property
    def strategy_id(self) -> str:
        return "trend_following_ema_macd"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def name(self) -> str:
        return "Trend-Following Baseline (EMA + MACD)"

    @property
    def description(self) -> str:
        return (
            "Experimental baseline emitting BUY/SELL/HOLD candidates using fast/slow EMA "
            "alignment, MACD histogram confirmation, and RSI overheat/oversold guards."
        )

    def default_params(self) -> TrendFollowingParams:
        return TrendFollowingParams()

    def parse_params(self, raw_params: dict[str, Any] | None) -> TrendFollowingParams:
        if not raw_params:
            return self.default_params()
        return TrendFollowingParams.model_validate(raw_params)

    def evaluate(
        self,
        *,
        symbol: str,
        exchange: str,
        interval: CandleInterval,
        candles: Sequence[CompletedCandleBar],
        as_of_utc: datetime,
        params: StrategyParams | None = None,
        benchmark_candles: Sequence[CompletedCandleBar] | None = None,
        benchmark_symbol: str = "NIFTYBEES",
    ) -> SignalCandidate:
        cfg = (
            params
            if isinstance(params, TrendFollowingParams)
            else self.parse_params(params.model_dump() if params else None)
        )
        cfg_hash = compute_config_hash(
            self.strategy_id,
            self.version,
            cfg.model_dump(mode="json"),
        )
        as_of = (
            as_of_utc.replace(tzinfo=UTC)
            if as_of_utc.tzinfo is None
            else as_of_utc.astimezone(UTC)
        )

        snapshot = compute_indicator_snapshot(
            symbol=symbol,
            exchange=exchange,
            interval=interval,
            candles=candles,
            as_of_utc=as_of,
            benchmark_candles=benchmark_candles,
            benchmark_symbol=benchmark_symbol,
            ema_fast_period=cfg.ema_fast,
            ema_slow_period=cfg.ema_slow,
            rsi_period=cfg.rsi_period,
            macd_fast=cfg.macd_fast,
            macd_slow=cfg.macd_slow,
            macd_signal=cfg.macd_signal,
            atr_period=cfg.atr_period,
            volatility_period=cfg.volatility_period,
            volume_period=cfg.volume_period,
        )

        min_required = max(cfg.ema_slow, cfg.macd_slow + cfg.macd_signal - 1, cfg.rsi_period + 1)
        missing: list[MissingDataDetail] = []
        if snapshot.ema_fast is None or snapshot.ema_slow is None:
            missing.append(
                MissingDataDetail(
                    field="ema",
                    required=f"{cfg.ema_slow} completed candles",
                    available=str(snapshot.completed_candle_count),
                    message="Insufficient completed candles to compute fast/slow EMA.",
                )
            )
        if snapshot.macd is None:
            macd_req = cfg.macd_slow + cfg.macd_signal - 1
            missing.append(
                MissingDataDetail(
                    field="macd",
                    required=f"{macd_req} completed candles",
                    available=str(snapshot.completed_candle_count),
                    message="Insufficient completed candles to compute MACD & signal line.",
                )
            )
        if snapshot.rsi is None:
            missing.append(
                MissingDataDetail(
                    field="rsi",
                    required=f"{cfg.rsi_period + 1} completed candles",
                    available=str(snapshot.completed_candle_count),
                    message="Insufficient completed candles to compute RSI.",
                )
            )

        if missing or snapshot.last_close is None or snapshot.last_candle_close_time is None:
            return SignalCandidate(
                symbol=symbol.upper(),
                exchange=exchange.upper(),
                interval=interval,
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                config_hash=cfg_hash,
                action=SignalAction.HOLD,
                status=SignalStatus.INSUFFICIENT_DATA,
                confidence=Decimal("0.00"),
                summary=(
                    f"HOLD (insufficient data): need at least {min_required} completed candles, "
                    f"got {snapshot.completed_candle_count}."
                ),
                factors=[],
                missing_data=missing,
                as_of_utc=as_of,
                candle_open_time=snapshot.last_candle_open_time,
                candle_close_time=snapshot.last_candle_close_time,
                expires_at=None,
                reference_close=snapshot.last_close,
                atr_at_signal=snapshot.atr,
                indicators=snapshot,
            )

        assert snapshot.ema_fast is not None
        assert snapshot.ema_slow is not None
        assert snapshot.macd is not None
        assert snapshot.rsi is not None

        bull_ema = snapshot.ema_fast > snapshot.ema_slow
        bear_ema = snapshot.ema_fast < snapshot.ema_slow
        bull_price = snapshot.last_close > snapshot.ema_slow
        bear_price = snapshot.last_close < snapshot.ema_slow
        bull_macd = snapshot.macd.histogram > Decimal("0")
        bear_macd = snapshot.macd.histogram < Decimal("0")
        not_overbought = snapshot.rsi < cfg.rsi_overbought
        not_oversold = snapshot.rsi > cfg.rsi_oversold

        factors = [
            ExplanationFactor(
                name="ema_alignment",
                observed=(
                    f"EMA{cfg.ema_fast}={snapshot.ema_fast} vs "
                    f"EMA{cfg.ema_slow}={snapshot.ema_slow}"
                ),
                condition=f"EMA{cfg.ema_fast} > EMA{cfg.ema_slow} (bull) / < (bear)",
                passed=bull_ema or bear_ema,
                weight="bullish" if bull_ema else ("bearish" if bear_ema else "neutral"),
            ),
            ExplanationFactor(
                name="price_vs_slow_ema",
                observed=f"close={snapshot.last_close} vs EMA{cfg.ema_slow}={snapshot.ema_slow}",
                condition=f"close > EMA{cfg.ema_slow} (bull) / < (bear)",
                passed=bull_price or bear_price,
                weight="bullish" if bull_price else ("bearish" if bear_price else "neutral"),
            ),
            ExplanationFactor(
                name="macd_histogram",
                observed=f"hist={snapshot.macd.histogram}",
                condition="hist > 0 (bull) / < 0 (bear)",
                passed=bull_macd or bear_macd,
                weight="bullish" if bull_macd else ("bearish" if bear_macd else "neutral"),
            ),
            ExplanationFactor(
                name="rsi_overheat_guard",
                observed=f"RSI{cfg.rsi_period}={snapshot.rsi}",
                condition=f"{cfg.rsi_oversold} < RSI < {cfg.rsi_overbought}",
                passed=not_overbought and not_oversold,
                weight="guard",
            ),
        ]

        expires_at = compute_signal_expiry(
            snapshot.last_candle_close_time,
            ttl_minutes=cfg.signal_ttl_minutes,
        )
        status = SignalStatus.EXPIRED if as_of > expires_at else SignalStatus.ACTIVE

        if bull_ema and bull_price and bull_macd and not_overbought:
            action = SignalAction.BUY
            confidence = Decimal("0.75")
            if (
                snapshot.volume
                and snapshot.volume.relative_volume is not None
                and snapshot.volume.relative_volume >= Decimal("1.2")
            ):
                    confidence = Decimal("0.85")
            summary = (
                f"BUY candidate: bullish EMA({cfg.ema_fast}/{cfg.ema_slow}) alignment, "
                f"close above slow EMA, positive MACD histogram ({snapshot.macd.histogram}), "
                f"and RSI ({snapshot.rsi}) below {cfg.rsi_overbought}."
            )
        elif bear_ema and bear_price and bear_macd and not_oversold:
            action = SignalAction.SELL
            confidence = Decimal("0.75")
            if (
                snapshot.volume
                and snapshot.volume.relative_volume is not None
                and snapshot.volume.relative_volume >= Decimal("1.2")
            ):
                    confidence = Decimal("0.85")
            summary = (
                f"SELL candidate: bearish EMA({cfg.ema_fast}/{cfg.ema_slow}) alignment, "
                f"close below slow EMA, negative MACD histogram ({snapshot.macd.histogram}), "
                f"and RSI ({snapshot.rsi}) above {cfg.rsi_oversold}."
            )
        else:
            action = SignalAction.HOLD
            confidence = Decimal("0.30")
            summary = (
                f"HOLD candidate: trend confirmation conditions not aligned "
                f"(EMA{cfg.ema_fast}={snapshot.ema_fast}, EMA{cfg.ema_slow}={snapshot.ema_slow}, "
                f"MACD hist={snapshot.macd.histogram}, RSI={snapshot.rsi})."
            )

        return SignalCandidate(
            symbol=symbol.upper(),
            exchange=exchange.upper(),
            interval=interval,
            strategy_id=self.strategy_id,
            strategy_version=self.version,
            config_hash=cfg_hash,
            action=action,
            status=status,
            confidence=confidence,
            summary=summary,
            factors=factors,
            missing_data=[],
            as_of_utc=as_of,
            candle_open_time=snapshot.last_candle_open_time,
            candle_close_time=snapshot.last_candle_close_time,
            expires_at=expires_at,
            reference_close=snapshot.last_close,
            atr_at_signal=snapshot.atr,
            indicators=snapshot,
        )
