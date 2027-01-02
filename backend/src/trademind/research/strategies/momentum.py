"""Experimental momentum baseline strategy (v1.0.0 — research only).

Rules evaluated strictly on completed candles (`close_time <= as_of_utc`):
- BUY candidate when:
  1. ROC momentum >= buy_momentum_pct (positive directional velocity)
  2. RSI inside [rsi_buy_min, rsi_buy_max] (strong without extreme exhaustion)
  3. Relative volume >= min_relative_volume (participation confirmation)
  4. Optional: if benchmark candles are present and `require_relative_strength=True`,
     excess return vs benchmark >= 0
- SELL candidate when:
  1. ROC momentum <= sell_momentum_pct (negative momentum)
  2. RSI <= rsi_sell_max (weak momentum regime)
  3. Relative volume >= min_relative_volume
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


class MomentumParams(StrategyParams):
    """Configurable parameters for the experimental momentum baseline."""

    momentum_period: int = Field(default=10, ge=2, le=120)
    buy_momentum_pct: Decimal = Field(default=Decimal("3.00"), ge=Decimal("0.10"))
    sell_momentum_pct: Decimal = Field(default=Decimal("-3.00"), le=Decimal("-0.10"))
    rsi_period: int = Field(default=14, ge=2, le=100)
    rsi_buy_min: Decimal = Field(default=Decimal("52"), ge=Decimal("1"), le=Decimal("99"))
    rsi_buy_max: Decimal = Field(default=Decimal("78"), ge=Decimal("1"), le=Decimal("99"))
    rsi_sell_max: Decimal = Field(default=Decimal("45"), ge=Decimal("1"), le=Decimal("99"))
    volume_period: int = Field(default=20, ge=2, le=252)
    min_relative_volume: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0"))
    rs_lookback: int = Field(default=20, ge=2, le=252)
    require_relative_strength: bool = False
    atr_period: int = Field(default=14, ge=2, le=100)
    volatility_period: int = Field(default=20, ge=2, le=252)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "MomentumParams":
        if self.rsi_buy_min >= self.rsi_buy_max:
            raise ValueError("rsi_buy_min must be strictly less than rsi_buy_max.")
        return self


class MomentumStrategy(ResearchStrategy):
    """Experimental ROC + RSI + Relative Volume momentum baseline (v1.0.0)."""

    @property
    def strategy_id(self) -> str:
        return "momentum_roc_rsi_volume"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def name(self) -> str:
        return "Momentum Baseline (ROC + RSI + Volume)"

    @property
    def description(self) -> str:
        return (
            "Experimental baseline emitting BUY/SELL/HOLD candidates using rate-of-change "
            "momentum, RSI regime bands, relative volume, and optional relative strength."
        )

    def default_params(self) -> MomentumParams:
        return MomentumParams()

    def parse_params(self, raw_params: dict[str, Any] | None) -> MomentumParams:
        if not raw_params:
            return self.default_params()
        return MomentumParams.model_validate(raw_params)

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
            if isinstance(params, MomentumParams)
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
            momentum_period=cfg.momentum_period,
            rsi_period=cfg.rsi_period,
            volume_period=cfg.volume_period,
            rs_lookback=cfg.rs_lookback,
            atr_period=cfg.atr_period,
            volatility_period=cfg.volatility_period,
        )

        missing: list[MissingDataDetail] = []
        if snapshot.momentum_pct is None:
            missing.append(
                MissingDataDetail(
                    field="momentum",
                    required=f"{cfg.momentum_period + 1} completed candles",
                    available=str(snapshot.completed_candle_count),
                    message="Insufficient completed candles to compute ROC momentum.",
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
        if snapshot.volume is None or snapshot.volume.relative_volume is None:
            missing.append(
                MissingDataDetail(
                    field="relative_volume",
                    required=f"{cfg.volume_period} completed candles with positive average volume",
                    available=str(snapshot.completed_candle_count),
                    message="Insufficient volume history to compute relative volume.",
                )
            )
        if cfg.require_relative_strength and snapshot.relative_strength is None:
            missing.append(
                MissingDataDetail(
                    field="relative_strength",
                    required=f"{cfg.rs_lookback + 1} aligned completed benchmark bars",
                    available="0",
                    message=(
                        f"Relative strength required against {benchmark_symbol} "
                        "but insufficient aligned benchmark bars exist."
                    ),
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
                    f"HOLD (insufficient data): missing "
                    f"{', '.join(m.field for m in missing)}."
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

        assert snapshot.momentum_pct is not None
        assert snapshot.rsi is not None
        assert snapshot.volume is not None
        assert snapshot.volume.relative_volume is not None

        bull_mom = snapshot.momentum_pct >= cfg.buy_momentum_pct
        bear_mom = snapshot.momentum_pct <= cfg.sell_momentum_pct
        bull_rsi = cfg.rsi_buy_min <= snapshot.rsi <= cfg.rsi_buy_max
        bear_rsi = snapshot.rsi <= cfg.rsi_sell_max
        vol_ok = snapshot.volume.relative_volume >= cfg.min_relative_volume

        rs_ok = True
        factors = [
            ExplanationFactor(
                name="roc_momentum",
                observed=f"ROC{cfg.momentum_period}={snapshot.momentum_pct}%",
                condition=f">= {cfg.buy_momentum_pct}% (buy) / <= {cfg.sell_momentum_pct}% (sell)",
                passed=bull_mom or bear_mom,
                weight="bullish" if bull_mom else ("bearish" if bear_mom else "neutral"),
            ),
            ExplanationFactor(
                name="rsi_regime",
                observed=f"RSI{cfg.rsi_period}={snapshot.rsi}",
                condition=(
                    f"[{cfg.rsi_buy_min}, {cfg.rsi_buy_max}] (buy) / <= {cfg.rsi_sell_max} (sell)"
                ),
                passed=bull_rsi or bear_rsi,
                weight="bullish" if bull_rsi else ("bearish" if bear_rsi else "neutral"),
            ),
            ExplanationFactor(
                name="relative_volume",
                observed=f"rel_vol={snapshot.volume.relative_volume}",
                condition=f">= {cfg.min_relative_volume}",
                passed=vol_ok,
                weight="guard",
            ),
        ]

        if snapshot.relative_strength is not None:
            rs_pos = snapshot.relative_strength.excess_return_pct >= Decimal("0")
            if cfg.require_relative_strength:
                rs_ok = rs_pos
            factors.append(
                ExplanationFactor(
                    name="relative_strength",
                    observed=(
                        f"excess={snapshot.relative_strength.excess_return_pct}% "
                        f"vs {snapshot.relative_strength.benchmark_symbol}"
                    ),
                    condition=">= 0.00%" if cfg.require_relative_strength else "informational",
                    passed=rs_pos or not cfg.require_relative_strength,
                    weight="bullish" if rs_pos else "bearish",
                )
            )

        expires_at = compute_signal_expiry(
            snapshot.last_candle_close_time,
            ttl_minutes=cfg.signal_ttl_minutes,
        )
        status = SignalStatus.EXPIRED if as_of > expires_at else SignalStatus.ACTIVE

        if bull_mom and bull_rsi and vol_ok and rs_ok:
            action = SignalAction.BUY
            confidence = Decimal("0.72")
            if (
                snapshot.relative_strength
                and snapshot.relative_strength.excess_return_pct > Decimal("0")
            ):
                confidence = Decimal("0.82")
            summary = (
                f"BUY candidate: positive momentum ({snapshot.momentum_pct}%), "
                f"RSI ({snapshot.rsi}) in [{cfg.rsi_buy_min}, {cfg.rsi_buy_max}], "
                f"and rel_vol ({snapshot.volume.relative_volume}) >= {cfg.min_relative_volume}."
            )
        elif bear_mom and bear_rsi and vol_ok:
            action = SignalAction.SELL
            confidence = Decimal("0.72")
            summary = (
                f"SELL candidate: negative momentum ({snapshot.momentum_pct}%), "
                f"weak RSI ({snapshot.rsi} <= {cfg.rsi_sell_max}), "
                f"and rel_vol ({snapshot.volume.relative_volume}) >= {cfg.min_relative_volume}."
            )
        else:
            action = SignalAction.HOLD
            confidence = Decimal("0.30")
            summary = (
                f"HOLD candidate: momentum conditions not met "
                f"(ROC={snapshot.momentum_pct}%, RSI={snapshot.rsi}, "
                f"rel_vol={snapshot.volume.relative_volume})."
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
