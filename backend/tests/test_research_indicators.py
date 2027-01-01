"""Unit tests for deterministic TA indicators with known fixtures & look-ahead guards."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trademind.domain.enums import CandleInterval
from trademind.research.indicators import (
    annualized_volatility,
    atr,
    compute_indicator_snapshot,
    ema,
    filter_completed_candles,
    macd,
    momentum,
    obv,
    relative_strength,
    rsi,
    sma,
    volume_metrics,
)
from trademind.research.models import CompletedCandleBar


def _make_bars(
    closes: list[str],
    *,
    start: datetime | None = None,
    volumes: list[int] | None = None,
    spread: str = "1.00",
) -> list[CompletedCandleBar]:
    base = start or datetime(2026, 11, 1, 3, 45, tzinfo=UTC)
    sp = Decimal(spread)
    bars: list[CompletedCandleBar] = []
    for i, c_str in enumerate(closes):
        close_p = Decimal(c_str)
        open_t = base + timedelta(days=i)
        close_t = open_t + timedelta(hours=6, minutes=15)
        vol = volumes[i] if volumes is not None else 1000
        bars.append(
            CompletedCandleBar(
                open_time=open_t,
                close_time=close_t,
                open=close_p,
                high=close_p + sp,
                low=max(Decimal("0.05"), close_p - sp),
                close=close_p,
                volume=vol,
            )
        )
    return bars


def test_sma_and_ema_match_known_values() -> None:
    vals = [Decimal(x) for x in ["10", "11", "12", "13", "14"]]
    assert sma(vals, 3) == Decimal("13.0000")
    assert sma(vals, 6) is None

    # EMA(3) seeded with SMA([10,11,12])=11; k=0.5
    # step 4 (13): 13*0.5 + 11*0.5 = 12.0000
    # step 5 (14): 14*0.5 + 12*0.5 = 13.0000
    assert ema(vals, 3) == Decimal("13.0000")
    assert ema(vals, 6) is None


def test_rsi_edge_cases_and_known_series() -> None:
    # Monotonically rising -> 100.00
    up = [Decimal(100 + i) for i in range(16)]
    assert rsi(up, 14) == Decimal("100.00")

    # Completely flat -> 50.00
    flat = [Decimal("100")] * 16
    assert rsi(flat, 14) == Decimal("50.00")

    # Monotonically falling -> 0.00
    down = [Decimal(200 - i) for i in range(16)]
    assert rsi(down, 14) == Decimal("0.00")

    # Insufficient bars -> None
    assert rsi([Decimal("100")] * 14, 14) is None

    # Hand-verified Wilder RSI(4) seed:
    # closes: 10, 12, 11, 13, 14 -> deltas: +2, -1, +2, +1
    # avg_gain = 5/4 = 1.25, avg_loss = 1/4 = 0.25, RS = 5 -> RSI = 100 - 100/6 = 83.33
    sample = [Decimal(x) for x in ["10", "12", "11", "13", "14"]]
    assert rsi(sample, 4) == Decimal("83.33")


def test_macd_positive_on_uptrend_and_none_when_short() -> None:
    short = [Decimal(100 + i) for i in range(30)]
    assert macd(short) is None

    rising = [Decimal(100 + (i * 2)) for i in range(45)]
    val = macd(rising)
    assert val is not None
    assert val.macd_line > Decimal("0")
    assert val.signal_line > Decimal("0")


def test_atr_incorporates_prior_close_gap() -> None:
    base = datetime(2026, 12, 1, 3, 45, tzinfo=UTC)
    bars = [
        CompletedCandleBar(
            open_time=base,
            close_time=base + timedelta(hours=6),
            open=Decimal("100"),
            high=Decimal("101"),
            low=Decimal("99"),
            close=Decimal("100"),
            volume=100,
        ),
        CompletedCandleBar(
            open_time=base + timedelta(days=1),
            close_time=base + timedelta(days=1, hours=6),
            open=Decimal("110"),
            high=Decimal("112"),
            low=Decimal("109"),
            close=Decimal("111"),
            volume=100,
        ),
        CompletedCandleBar(
            open_time=base + timedelta(days=2),
            close_time=base + timedelta(days=2, hours=6),
            open=Decimal("111"),
            high=Decimal("113"),
            low=Decimal("110"),
            close=Decimal("112"),
            volume=100,
        ),
    ]
    # Bar 1 TR = max(112-109=3, |112-100|=12, |109-100|=9) = 12
    # Bar 2 TR = max(113-110=3, |113-111|=2, |110-111|=1) = 3
    # ATR(2) seed = (12 + 3) / 2 = 7.5000
    assert atr(bars, 2) == Decimal("7.5000")


def test_volatility_momentum_volume_and_obv() -> None:
    flat = [Decimal("100")] * 25
    assert annualized_volatility(flat, 20) == Decimal("0.0000")

    alternating = [Decimal("100" if i % 2 == 0 else "102") for i in range(25)]
    vol = annualized_volatility(alternating, 20)
    assert vol is not None
    assert vol > Decimal("0")

    mom_abs, mom_pct = momentum([Decimal("100"), Decimal("105"), Decimal("110")], 2)
    assert mom_abs == Decimal("10.0000")
    assert mom_pct == Decimal("10.00")

    bars = _make_bars(["100", "105", "103", "108"], volumes=[100, 200, 150, 300])
    assert obv(bars) == 200 - 150 + 300  # 350
    vm = volume_metrics(bars, period=4)
    assert vm is not None
    assert vm.volume_sma == Decimal("187.5000")
    assert vm.relative_volume == Decimal("1.6000")


def test_relative_strength_aligns_strictly_by_completed_date() -> None:
    sym_bars = _make_bars([str(100 + i * 2) for i in range(25)])
    bench_bars = _make_bars([str(100 + i) for i in range(25)])
    rs = relative_strength(
        sym_bars,
        bench_bars,
        benchmark_symbol="NIFTYBEES",
        lookback_periods=20,
    )
    assert rs is not None
    assert rs.benchmark_symbol == "NIFTYBEES"
    assert rs.excess_return_pct > Decimal("0")
    assert rs.symbol_return_pct > rs.benchmark_return_pct


def test_look_ahead_bias_prevented_by_completed_candle_cutoff() -> None:
    bars = _make_bars([str(100 + i) for i in range(45)])
    cutoff = bars[-1].close_time

    # Append violent future bars after cutoff (must be completely invisible!)
    future_bar_1 = CompletedCandleBar(
        open_time=bars[-1].open_time + timedelta(days=1),
        close_time=bars[-1].close_time + timedelta(days=1),
        open=Decimal("5000"),
        high=Decimal("9999"),
        low=Decimal("4500"),
        close=Decimal("9000"),
        volume=99_999_999,
    )
    with_future = [*bars, future_bar_1]

    filtered, excluded = filter_completed_candles(with_future, cutoff)
    assert excluded == 1
    assert len(filtered) == 45

    snap_clean = compute_indicator_snapshot(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=bars,
        as_of_utc=cutoff,
    )
    snap_with_future = compute_indicator_snapshot(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        candles=with_future,
        as_of_utc=cutoff,
    )
    assert snap_with_future.excluded_incomplete_count == 1
    assert snap_clean.last_close == snap_with_future.last_close
    assert snap_clean.ema_fast == snap_with_future.ema_fast
    assert snap_clean.ema_slow == snap_with_future.ema_slow
    assert snap_clean.rsi == snap_with_future.rsi
    assert snap_clean.macd == snap_with_future.macd
    assert snap_clean.atr == snap_with_future.atr
    assert snap_clean.volatility_annualized == snap_with_future.volatility_annualized
