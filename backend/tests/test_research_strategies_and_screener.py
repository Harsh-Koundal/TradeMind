"""Tests for versioned strategies, explanations, expiration, screener & look-ahead safety."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from tests.trend_data import bullish_closes
from trademind.domain.enums import CandleInterval
from trademind.research.models import (
    CompletedCandleBar,
    ScreenCriteria,
    SignalAction,
    SignalStatus,
)
from trademind.research.screener import screen_symbol
from trademind.research.strategies.momentum import MomentumParams, MomentumStrategy
from trademind.research.strategies.trend_following import (
    TrendFollowingParams,
    TrendFollowingStrategy,
)


def _series_bars(
    closes: list[Decimal],
    *,
    volumes: list[int] | None = None,
    spread: Decimal = Decimal("1.00"),
) -> list[CompletedCandleBar]:
    base = datetime(2026, 10, 1, 3, 45, tzinfo=UTC)
    bars: list[CompletedCandleBar] = []
    for i, c in enumerate(closes):
        open_t = base + timedelta(days=i)
        close_t = open_t + timedelta(hours=6, minutes=15)
        bars.append(
            CompletedCandleBar(
                open_time=open_t,
                close_time=close_t,
                open=c,
                high=c + spread,
                low=max(Decimal("0.50"), c - spread),
                close=c,
                volume=volumes[i] if volumes is not None else 100_000,
            )
        )
    return bars


def _gentle_uptrend(count: int = 50) -> list[Decimal]:
    # Small pullbacks can leave RSI above the trend strategy overheat threshold.
    closes: list[Decimal] = []
    price = Decimal("100.00")
    for i in range(count):
        if i % 4 == 3:
            price -= Decimal("0.80")
        else:
            price += Decimal("1.00")
        closes.append(price)
    return closes


def test_overheated_uptrend_is_held_despite_positive_macd() -> None:
    bars = _series_bars(_gentle_uptrend(55))
    candidate = TrendFollowingStrategy().evaluate(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=bars,
        as_of_utc=bars[-1].close_time,
    )
    assert candidate.indicators.rsi > 75
    assert candidate.indicators.macd.histogram > 0
    assert candidate.action == SignalAction.HOLD


def test_trend_following_buy_sell_insufficient_and_expiry() -> None:
    strategy = TrendFollowingStrategy()
    assert strategy.version == "1.0.0"

    up_bars = _series_bars(bullish_closes(55))
    as_of = up_bars[-1].close_time + timedelta(minutes=30)
    buy_cand = strategy.evaluate(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars,
        as_of_utc=as_of,
    )
    assert buy_cand.action == SignalAction.BUY
    assert buy_cand.status == SignalStatus.ACTIVE
    assert buy_cand.order_execution_enabled is False
    assert buy_cand.is_experimental is True
    assert len(buy_cand.factors) == 4
    assert buy_cand.expires_at is not None

    # Past TTL -> EXPIRED
    expired_cand = strategy.evaluate(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars,
        as_of_utc=buy_cand.expires_at + timedelta(minutes=1),
    )
    assert expired_cand.status == SignalStatus.EXPIRED

    # Downtrend -> SELL
    down_bars = _series_bars([Decimal("300") - close for close in bullish_closes(55)])
    sell_cand = strategy.evaluate(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=down_bars,
        as_of_utc=down_bars[-1].close_time,
    )
    assert sell_cand.action == SignalAction.SELL

    # Insufficient data -> HOLD with structured missing_data
    short_cand = strategy.evaluate(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars[:10],
        as_of_utc=up_bars[9].close_time,
    )
    assert short_cand.action == SignalAction.HOLD
    assert short_cand.status == SignalStatus.INSUFFICIENT_DATA
    assert len(short_cand.missing_data) >= 2


def test_strategy_config_hash_changes_with_params_and_prevents_look_ahead() -> None:
    strategy = TrendFollowingStrategy()
    up_bars = _series_bars(_gentle_uptrend(50))
    cutoff = up_bars[-1].close_time

    default_cand = strategy.evaluate(
        symbol="TCS",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars,
        as_of_utc=cutoff,
    )
    custom_cand = strategy.evaluate(
        symbol="TCS",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars,
        as_of_utc=cutoff,
        params=TrendFollowingParams(ema_fast=5, ema_slow=15),
    )
    assert default_cand.config_hash != custom_cand.config_hash

    # Inject huge future crash bar after cutoff; result must remain identical!
    future_crash = CompletedCandleBar(
        open_time=up_bars[-1].open_time + timedelta(days=1),
        close_time=up_bars[-1].close_time + timedelta(days=1),
        open=Decimal("50"),
        high=Decimal("51"),
        low=Decimal("10"),
        close=Decimal("12"),
        volume=9_000_000,
    )
    future_cand = strategy.evaluate(
        symbol="TCS",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=[*up_bars, future_crash],
        as_of_utc=cutoff,
    )
    assert future_cand.action == default_cand.action
    assert future_cand.confidence == default_cand.confidence
    assert future_cand.reference_close == default_cand.reference_close
    assert future_cand.expires_at == default_cand.expires_at
    assert future_cand.indicators.excluded_incomplete_count == 1


def test_momentum_strategy_with_volume_and_relative_strength() -> None:
    strategy = MomentumStrategy()
    closes = _gentle_uptrend(40)
    volumes = [100_000] * 39 + [180_000]  # strong final bar relative volume
    sym_bars = _series_bars(closes, volumes=volumes)
    bench_bars = _series_bars([Decimal("100") + Decimal(i) * Decimal("0.10") for i in range(40)])

    cand = strategy.evaluate(
        symbol="INFY",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=sym_bars,
        as_of_utc=sym_bars[-1].close_time,
        params=MomentumParams(require_relative_strength=True, buy_momentum_pct=Decimal("2.0")),
        benchmark_candles=bench_bars,
        benchmark_symbol="NIFTYBEES",
    )
    assert cand.action == SignalAction.BUY
    assert cand.indicators.relative_strength is not None
    assert cand.indicators.relative_strength.excess_return_pct > Decimal("0")

    # Missing benchmark when required -> INSUFFICIENT_DATA
    missing_bench = strategy.evaluate(
        symbol="INFY",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=sym_bars,
        as_of_utc=sym_bars[-1].close_time,
        params=MomentumParams(require_relative_strength=True),
        benchmark_candles=None,
    )
    assert missing_bench.status == SignalStatus.INSUFFICIENT_DATA
    assert any(m.field == "relative_strength" for m in missing_bench.missing_data)


def test_screener_matches_valid_and_skips_insufficient_data() -> None:
    up_bars = _series_bars(bullish_closes(50), volumes=[150_000] * 50)
    criteria = ScreenCriteria(
        min_completed_candles=35,
        require_above_ema_slow=True,
        require_ema_fast_above_slow=True,
        allowed_actions=[SignalAction.BUY],
    )

    matched = screen_symbol(
        symbol="SBIN",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars,
        as_of_utc=up_bars[-1].close_time,
        criteria=criteria,
        strategy=TrendFollowingStrategy(),
    )
    assert matched.matched is True
    assert matched.skipped is False
    assert matched.candidate is not None
    assert matched.candidate.action == SignalAction.BUY

    skipped = screen_symbol(
        symbol="NEWIPO",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=up_bars[:5],
        as_of_utc=up_bars[4].close_time,
        criteria=criteria,
    )
    assert skipped.matched is False
    assert skipped.skipped is True
    assert skipped.skip_reason is not None
