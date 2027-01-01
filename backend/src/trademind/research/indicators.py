"""Deterministic Decimal technical analysis engine (strictly zero look-ahead bias).

All indicator functions:
- Operate solely on `CompletedCandleBar` sequences ordered ascending by `open_time`.
- Use exact `Decimal` arithmetic (`ROUND_HALF_EVEN`) — no floats or third-party randomness.
- Return `None` (never `NaN`, `Infinity`, or fabricated values) when warm-up bars are insufficient.
- Use `filter_completed_candles(candles, as_of_utc)` to strip any bar where `close_time > as_of_utc`.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal

from trademind.domain.enums import CandleInterval
from trademind.research.models import (
    CompletedCandleBar,
    IndicatorSnapshot,
    MACDValue,
    RelativeStrengthValue,
    VolumeMetrics,
)

PRICE_SCALE = Decimal("0.0001")
PCT_SCALE = Decimal("0.01")
RATIO_SCALE = Decimal("0.0001")
TRADING_DAYS_PER_YEAR = Decimal("252")
SQRT_252 = TRADING_DAYS_PER_YEAR.sqrt()


def _q(value: Decimal, scale: Decimal = PRICE_SCALE) -> Decimal:
    return value.quantize(scale, rounding=ROUND_HALF_EVEN)


def _as_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC)


def filter_completed_candles(
    candles: Sequence[CompletedCandleBar],
    as_of_utc: datetime,
) -> tuple[list[CompletedCandleBar], int]:
    """Return completed candles (`close_time <= as_of_utc`) sorted ascending by `open_time`.

    Returns `(completed_bars, excluded_count)` so callers can audit how many
    in-progress or future candles were stripped to prevent look-ahead bias.
    """
    cutoff = _as_utc(as_of_utc)
    completed: list[CompletedCandleBar] = []
    excluded = 0

    for bar in candles:
        open_utc = _as_utc(bar.open_time)
        close_utc = _as_utc(bar.close_time)
        if close_utc <= cutoff:
            completed.append(
                bar.model_copy(update={"open_time": open_utc, "close_time": close_utc})
            )
        else:
            excluded += 1

    # Deduplicate defensively on open_time (latest wins) and sort strictly chronologically.
    by_open: dict[datetime, CompletedCandleBar] = {}
    for bar in completed:
        by_open[bar.open_time] = bar
    ordered = [by_open[k] for k in sorted(by_open)]
    return ordered, excluded


def sma_series(values: Sequence[Decimal], period: int) -> list[Decimal | None]:
    """Simple Moving Average series. First `period - 1` entries are None."""
    if period <= 0:
        raise ValueError("SMA period must be strictly positive.")
    out: list[Decimal | None] = [None] * len(values)
    if len(values) < period:
        return out

    running = sum(values[:period], start=Decimal("0"))
    out[period - 1] = _q(running / Decimal(period))
    for i in range(period, len(values)):
        running += values[i] - values[i - period]
        out[i] = _q(running / Decimal(period))
    return out


def sma(values: Sequence[Decimal], period: int) -> Decimal | None:
    """Latest Simple Moving Average value, or None if insufficient data."""
    series = sma_series(values, period)
    return series[-1] if series else None


def ema_series(values: Sequence[Decimal], period: int) -> list[Decimal | None]:
    """Exponential Moving Average seeded with the SMA of the first `period` values."""
    if period <= 0:
        raise ValueError("EMA period must be strictly positive.")
    out: list[Decimal | None] = [None] * len(values)
    if len(values) < period:
        return out

    multiplier = Decimal("2") / Decimal(period + 1)
    one_minus_k = Decimal("1") - multiplier
    seed = sum(values[:period], start=Decimal("0")) / Decimal(period)
    current = seed
    out[period - 1] = _q(current)

    for i in range(period, len(values)):
        current = (values[i] * multiplier) + (current * one_minus_k)
        out[i] = _q(current)
    return out


def ema(values: Sequence[Decimal], period: int) -> Decimal | None:
    """Latest Exponential Moving Average value, or None if insufficient data."""
    series = ema_series(values, period)
    return series[-1] if series else None


def rsi_series(closes: Sequence[Decimal], period: int = 14) -> list[Decimal | None]:
    """Wilder's smoothed Relative Strength Index (0..100).

    Requires at least `period + 1` close prices to compute the initial seed.
    """
    if period <= 0:
        raise ValueError("RSI period must be strictly positive.")
    out: list[Decimal | None] = [None] * len(closes)
    if len(closes) < period + 1:
        return out

    gains: list[Decimal] = []
    losses: list[Decimal] = []
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, Decimal("0")))
        losses.append(max(-delta, Decimal("0")))

    avg_gain = sum(gains, start=Decimal("0")) / Decimal(period)
    avg_loss = sum(losses, start=Decimal("0")) / Decimal(period)

    def _compute_rsi(ag: Decimal, al: Decimal) -> Decimal:
        if al == Decimal("0"):
            return Decimal("100.00") if ag > Decimal("0") else Decimal("50.00")
        rs = ag / al
        raw = Decimal("100") - (Decimal("100") / (Decimal("1") + rs))
        return _q(raw, PCT_SCALE)

    out[period] = _compute_rsi(avg_gain, avg_loss)
    period_dec = Decimal(period)
    prev_weight = Decimal(period - 1)

    for i in range(period + 1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gain = max(delta, Decimal("0"))
        loss = max(-delta, Decimal("0"))
        avg_gain = ((avg_gain * prev_weight) + gain) / period_dec
        avg_loss = ((avg_loss * prev_weight) + loss) / period_dec
        out[i] = _compute_rsi(avg_gain, avg_loss)
    return out


def rsi(closes: Sequence[Decimal], period: int = 14) -> Decimal | None:
    """Latest Wilder's RSI value, or None if insufficient data."""
    series = rsi_series(closes, period)
    return series[-1] if series else None


def macd(
    closes: Sequence[Decimal],
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> MACDValue | None:
    """Compute latest MACD line, signal line, and histogram.

    Requires `fast_period < slow_period` and at least `slow_period + signal_period - 1` bars.
    """
    if fast_period <= 0 or slow_period <= 0 or signal_period <= 0:
        raise ValueError("MACD periods must be strictly positive.")
    if fast_period >= slow_period:
        raise ValueError("MACD fast_period must be less than slow_period.")

    min_required = slow_period + signal_period - 1
    if len(closes) < min_required:
        return None

    fast_vals = ema_series(closes, fast_period)
    slow_vals = ema_series(closes, slow_period)
    macd_line_vals: list[Decimal] = []
    for f_val, s_val in zip(fast_vals, slow_vals, strict=True):
        if f_val is not None and s_val is not None:
            macd_line_vals.append(f_val - s_val)

    if len(macd_line_vals) < signal_period:
        return None

    signal_vals = ema_series(macd_line_vals, signal_period)
    latest_macd = macd_line_vals[-1]
    latest_signal = signal_vals[-1]
    if latest_signal is None:
        return None

    return MACDValue(
        macd_line=_q(latest_macd),
        signal_line=_q(latest_signal),
        histogram=_q(latest_macd - latest_signal),
    )


def true_range_series(candles: Sequence[CompletedCandleBar]) -> list[Decimal]:
    """True Range series starting from index 0 (`H - L` on first bar)."""
    if not candles:
        return []
    tr_values: list[Decimal] = [candles[0].high - candles[0].low]
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        high_low = candles[i].high - candles[i].low
        high_prev = abs(candles[i].high - prev_close)
        low_prev = abs(candles[i].low - prev_close)
        tr_values.append(max(high_low, high_prev, low_prev))
    return tr_values


def atr(candles: Sequence[CompletedCandleBar], period: int = 14) -> Decimal | None:
    """Wilder's smoothed Average True Range.

    Requires at least `period + 1` completed candles so every TR in the initial
    `period`-bar average incorporates the prior close.
    """
    if period <= 0:
        raise ValueError("ATR period must be strictly positive.")
    if len(candles) < period + 1:
        return None

    tr_values = true_range_series(candles)
    # Seed with bars 1..period (each includes previous close gap).
    current_atr = sum(tr_values[1 : period + 1], start=Decimal("0")) / Decimal(period)
    period_dec = Decimal(period)
    prev_weight = Decimal(period - 1)
    for tr in tr_values[period + 1 :]:
        current_atr = ((current_atr * prev_weight) + tr) / period_dec
    return _q(current_atr)


def annualized_volatility(
    closes: Sequence[Decimal],
    period: int = 20,
    annualization_factor: Decimal = TRADING_DAYS_PER_YEAR,
) -> Decimal | None:
    """Annualized sample standard deviation of simple close-to-close returns.

    Returns a decimal fraction (e.g. `0.2450` = 24.50% annualized volatility).
    Requires at least `period + 1` close prices and `period >= 2`.
    """
    if period < 2:
        raise ValueError("Volatility period must be at least 2.")
    if len(closes) < period + 1:
        return None

    window_closes = closes[-(period + 1) :]
    returns: list[Decimal] = []
    for i in range(1, len(window_closes)):
        prev = window_closes[i - 1]
        if prev <= Decimal("0"):
            return None
        returns.append((window_closes[i] - prev) / prev)

    mean = sum(returns, start=Decimal("0")) / Decimal(len(returns))
    variance = sum((r - mean) ** 2 for r in returns) / Decimal(len(returns) - 1)
    std_dev = variance.sqrt()
    ann = std_dev * annualization_factor.sqrt()
    return _q(ann, RATIO_SCALE)


def momentum(
    closes: Sequence[Decimal],
    period: int = 10,
) -> tuple[Decimal | None, Decimal | None]:
    """Compute (absolute momentum, percentage ROC) over `period` bars.

    Requires at least `period + 1` close prices.
    """
    if period <= 0:
        raise ValueError("Momentum period must be strictly positive.")
    if len(closes) < period + 1:
        return None, None
    prior = closes[-(period + 1)]
    if prior <= Decimal("0"):
        return None, None
    current = closes[-1]
    abs_mom = _q(current - prior)
    pct_roc = _q(((current - prior) / prior) * Decimal("100"), PCT_SCALE)
    return abs_mom, pct_roc


def obv(candles: Sequence[CompletedCandleBar]) -> int:
    """On-Balance Volume cumulative total over completed candles."""
    total = 0
    for i in range(1, len(candles)):
        if candles[i].close > candles[i - 1].close:
            total += candles[i].volume
        elif candles[i].close < candles[i - 1].close:
            total -= candles[i].volume
    return total


def volume_metrics(
    candles: Sequence[CompletedCandleBar],
    period: int = 20,
) -> VolumeMetrics | None:
    """Compute current volume, volume SMA, relative volume ratio, and OBV."""
    if not candles:
        return None
    if period <= 0:
        raise ValueError("Volume SMA period must be strictly positive.")

    vols = [Decimal(c.volume) for c in candles]
    vol_sma = sma(vols, period)
    current_vol = candles[-1].volume
    rel_vol: Decimal | None = None
    if vol_sma is not None and vol_sma > Decimal("0"):
        rel_vol = _q(Decimal(current_vol) / vol_sma, RATIO_SCALE)

    return VolumeMetrics(
        current_volume=current_vol,
        volume_sma=vol_sma,
        relative_volume=rel_vol,
        obv=obv(candles),
    )


def relative_strength(
    symbol_candles: Sequence[CompletedCandleBar],
    benchmark_candles: Sequence[CompletedCandleBar],
    *,
    benchmark_symbol: str,
    lookback_periods: int = 20,
) -> RelativeStrengthValue | None:
    """Compute price ratio & excess return vs benchmark over aligned completed dates.

    Strictly aligns by `open_time` calendar date (UTC date) using only completed bars
    present in both series — never forward-fills from future benchmark observations.
    """
    if lookback_periods <= 0:
        raise ValueError("Relative strength lookback_periods must be strictly positive.")
    if not symbol_candles or not benchmark_candles:
        return None

    bench_by_date = {_as_utc(b.open_time).date(): b.close for b in benchmark_candles}
    aligned: list[tuple[Decimal, Decimal]] = []
    for bar in symbol_candles:
        bench_close = bench_by_date.get(_as_utc(bar.open_time).date())
        if bench_close is not None and bench_close > Decimal("0") and bar.close > Decimal("0"):
            aligned.append((bar.close, bench_close))

    if len(aligned) < lookback_periods + 1:
        return None

    sym_start, bench_start = aligned[-(lookback_periods + 1)]
    sym_end, bench_end = aligned[-1]

    sym_ret = ((sym_end - sym_start) / sym_start) * Decimal("100")
    bench_ret = ((bench_end - bench_start) / bench_start) * Decimal("100")
    excess = sym_ret - bench_ret
    ratio = sym_end / bench_end

    return RelativeStrengthValue(
        benchmark_symbol=benchmark_symbol.upper(),
        lookback_periods=lookback_periods,
        aligned_bars=len(aligned),
        price_ratio=_q(ratio, RATIO_SCALE),
        symbol_return_pct=_q(sym_ret, PCT_SCALE),
        benchmark_return_pct=_q(bench_ret, PCT_SCALE),
        excess_return_pct=_q(excess, PCT_SCALE),
    )


def compute_indicator_snapshot(
    *,
    symbol: str,
    exchange: str,
    interval: CandleInterval,
    candles: Sequence[CompletedCandleBar],
    as_of_utc: datetime,
    benchmark_candles: Sequence[CompletedCandleBar] | None = None,
    benchmark_symbol: str = "NIFTYBEES",
    sma_fast_period: int = 10,
    sma_slow_period: int = 20,
    ema_fast_period: int = 9,
    ema_slow_period: int = 21,
    rsi_period: int = 14,
    macd_fast: int = 12,
    macd_slow: int = 26,
    macd_signal: int = 9,
    atr_period: int = 14,
    volatility_period: int = 20,
    momentum_period: int = 10,
    volume_period: int = 20,
    rs_lookback: int = 20,
) -> IndicatorSnapshot:
    """Compute a complete indicator snapshot strictly from completed candles <= `as_of_utc`."""
    completed, excluded = filter_completed_candles(candles, as_of_utc)
    cutoff = _as_utc(as_of_utc)

    if not completed:
        return IndicatorSnapshot(
            symbol=symbol.upper(),
            exchange=exchange.upper(),
            interval=interval,
            as_of_utc=cutoff,
            completed_candle_count=0,
            excluded_incomplete_count=excluded,
            missing_indicators=[
                "sma_fast",
                "sma_slow",
                "ema_fast",
                "ema_slow",
                "rsi",
                "macd",
                "atr",
                "volatility_annualized",
                "momentum",
                "volume",
                "relative_strength",
            ],
        )

    closes = [bar.close for bar in completed]
    sma_f = sma(closes, sma_fast_period)
    sma_s = sma(closes, sma_slow_period)
    ema_f = ema(closes, ema_fast_period)
    ema_s = ema(closes, ema_slow_period)
    rsi_val = rsi(closes, rsi_period)
    macd_val = macd(closes, macd_fast, macd_slow, macd_signal)
    atr_val = atr(completed, atr_period)
    vol_ann = annualized_volatility(closes, volatility_period)
    mom_abs, mom_pct = momentum(closes, momentum_period)
    vol_metrics = volume_metrics(completed, volume_period)

    rs_val: RelativeStrengthValue | None = None
    if benchmark_candles:
        completed_bench, _ = filter_completed_candles(benchmark_candles, as_of_utc)
        rs_val = relative_strength(
            completed,
            completed_bench,
            benchmark_symbol=benchmark_symbol,
            lookback_periods=rs_lookback,
        )

    missing: list[str] = []
    if sma_f is None:
        missing.append("sma_fast")
    if sma_s is None:
        missing.append("sma_slow")
    if ema_f is None:
        missing.append("ema_fast")
    if ema_s is None:
        missing.append("ema_slow")
    if rsi_val is None:
        missing.append("rsi")
    if macd_val is None:
        missing.append("macd")
    if atr_val is None:
        missing.append("atr")
    if vol_ann is None:
        missing.append("volatility_annualized")
    if mom_pct is None:
        missing.append("momentum")
    if vol_metrics is None or vol_metrics.volume_sma is None:
        missing.append("volume_sma")
    if rs_val is None:
        missing.append("relative_strength")

    last_bar = completed[-1]
    return IndicatorSnapshot(
        symbol=symbol.upper(),
        exchange=exchange.upper(),
        interval=interval,
        as_of_utc=cutoff,
        last_candle_open_time=last_bar.open_time,
        last_candle_close_time=last_bar.close_time,
        completed_candle_count=len(completed),
        excluded_incomplete_count=excluded,
        last_close=_q(last_bar.close),
        sma_fast=sma_f,
        sma_slow=sma_s,
        ema_fast=ema_f,
        ema_slow=ema_s,
        rsi=rsi_val,
        macd=macd_val,
        atr=atr_val,
        volatility_annualized=vol_ann,
        momentum_abs=mom_abs,
        momentum_pct=mom_pct,
        volume=vol_metrics,
        relative_strength=rs_val,
        missing_indicators=missing,
    )
