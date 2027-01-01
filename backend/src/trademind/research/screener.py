"""Deterministic stock screener with explicit missing-data handling."""

from collections.abc import Sequence
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from trademind.domain.enums import CandleInterval
from trademind.research.indicators import compute_indicator_snapshot
from trademind.research.models import (
    CompletedCandleBar,
    IndicatorSnapshot,
    ScreenCriteria,
    ScreenMatchItem,
    SignalCandidate,
)
from trademind.research.strategies.base import ResearchStrategy


def _compute_rank_score(
    snapshot: IndicatorSnapshot,
    candidate: SignalCandidate | None,
) -> Decimal:
    """Deterministic ranking score combining momentum, relative strength & confidence."""
    score = Decimal("0")
    if snapshot.momentum_pct is not None:
        score += max(Decimal("-50"), min(Decimal("50"), snapshot.momentum_pct))
    if snapshot.relative_strength is not None:
        score += max(
            Decimal("-25"),
            min(Decimal("25"), snapshot.relative_strength.excess_return_pct),
        )
    if candidate is not None:
        score += candidate.confidence * Decimal("20")
    return score.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def screen_symbol(
    *,
    symbol: str,
    exchange: str,
    interval: CandleInterval,
    candles: Sequence[CompletedCandleBar],
    as_of_utc: datetime,
    criteria: ScreenCriteria,
    benchmark_candles: Sequence[CompletedCandleBar] | None = None,
    benchmark_symbol: str = "NIFTYBEES",
    strategy: ResearchStrategy | None = None,
    strategy_params: dict[str, Any] | None = None,
) -> ScreenMatchItem:
    """Evaluate a single symbol against technical criteria and optional strategy."""
    snapshot = compute_indicator_snapshot(
        symbol=symbol,
        exchange=exchange,
        interval=interval,
        candles=candles,
        as_of_utc=as_of_utc,
        benchmark_candles=benchmark_candles,
        benchmark_symbol=benchmark_symbol,
    )

    if snapshot.completed_candle_count < criteria.min_completed_candles:
        return ScreenMatchItem(
            symbol=symbol.upper(),
            exchange=exchange.upper(),
            matched=False,
            skipped=True,
            skip_reason=(
                f"Insufficient completed candles: need {criteria.min_completed_candles}, "
                f"have {snapshot.completed_candle_count}."
            ),
            indicators=snapshot,
        )

    failed: list[str] = []
    if criteria.min_close is not None and (
        snapshot.last_close is None or snapshot.last_close < criteria.min_close
    ):
        failed.append("min_close")
    if criteria.max_close is not None and (
        snapshot.last_close is None or snapshot.last_close > criteria.max_close
    ):
        failed.append("max_close")
    if criteria.min_volume_sma is not None and (
        snapshot.volume is None
        or snapshot.volume.volume_sma is None
        or snapshot.volume.volume_sma < criteria.min_volume_sma
    ):
        failed.append("min_volume_sma")
    if criteria.min_relative_volume is not None and (
        snapshot.volume is None
        or snapshot.volume.relative_volume is None
        or snapshot.volume.relative_volume < criteria.min_relative_volume
    ):
        failed.append("min_relative_volume")
    if criteria.min_rsi is not None and (snapshot.rsi is None or snapshot.rsi < criteria.min_rsi):
        failed.append("min_rsi")
    if criteria.max_rsi is not None and (snapshot.rsi is None or snapshot.rsi > criteria.max_rsi):
        failed.append("max_rsi")
    if criteria.min_momentum_pct is not None and (
        snapshot.momentum_pct is None or snapshot.momentum_pct < criteria.min_momentum_pct
    ):
        failed.append("min_momentum_pct")
    if criteria.max_volatility_annualized is not None and (
        snapshot.volatility_annualized is None
        or snapshot.volatility_annualized > criteria.max_volatility_annualized
    ):
        failed.append("max_volatility_annualized")
    if criteria.min_rs_excess_return_pct is not None and (
        snapshot.relative_strength is None
        or snapshot.relative_strength.excess_return_pct < criteria.min_rs_excess_return_pct
    ):
        failed.append("min_rs_excess_return_pct")
    if criteria.require_above_ema_slow and (
        snapshot.last_close is None
        or snapshot.ema_slow is None
        or snapshot.last_close <= snapshot.ema_slow
    ):
        failed.append("require_above_ema_slow")
    if criteria.require_ema_fast_above_slow and (
        snapshot.ema_fast is None
        or snapshot.ema_slow is None
        or snapshot.ema_fast <= snapshot.ema_slow
    ):
        failed.append("require_ema_fast_above_slow")
    if criteria.require_positive_macd_histogram and (
        snapshot.macd is None or snapshot.macd.histogram <= Decimal("0")
    ):
        failed.append("require_positive_macd_histogram")

    candidate: SignalCandidate | None = None
    if strategy is not None:
        parsed = strategy.parse_params(strategy_params)
        candidate = strategy.evaluate(
            symbol=symbol,
            exchange=exchange,
            interval=interval,
            candles=candles,
            as_of_utc=as_of_utc,
            params=parsed,
            benchmark_candles=benchmark_candles,
            benchmark_symbol=benchmark_symbol,
        )
        if criteria.allowed_actions and candidate.action not in criteria.allowed_actions:
            failed.append("allowed_actions")

    matched = len(failed) == 0
    return ScreenMatchItem(
        symbol=symbol.upper(),
        exchange=exchange.upper(),
        matched=matched,
        skipped=False,
        failed_criteria=failed,
        score=_compute_rank_score(snapshot, candidate),
        indicators=snapshot,
        candidate=candidate,
    )
