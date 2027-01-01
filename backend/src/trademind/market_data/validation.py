"""Data validation, deduplication, and market-aware freshness checks."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from trademind.domain.enums import CandleInterval
from trademind.domain.money import MONEY_SCALE, parse_money_amount
from trademind.market_data.calendar import IST, NSEMarketCalendar
from trademind.market_data.provider import (
    INTERVAL_DURATION_MINUTES,
    RawCandle,
    RawQuote,
    ValidatedCandle,
    ValidatedQuote,
)


@dataclass(frozen=True)
class RejectedRecord:
    """Audit record describing why a raw candle or quote was rejected."""

    symbol: str
    reason: str
    timestamp: str | None = None


@dataclass(frozen=True)
class CandleValidationResult:
    """Outcome of validating and deduplicating a batch of raw candles."""

    accepted: list[ValidatedCandle]
    rejected: list[RejectedRecord]
    duplicates_collapsed: int


@dataclass(frozen=True)
class QuoteValidationResult:
    """Outcome of validating a batch of raw quotes."""

    accepted: list[ValidatedQuote]
    rejected: list[RejectedRecord]


@dataclass(frozen=True)
class FreshnessEvaluation:
    """Result of evaluating quote or candle freshness against the NSE calendar."""

    is_stale: bool
    age_seconds: float | None
    reason: str


def _ensure_utc(ts: datetime) -> datetime:
    """Convert timezone-aware timestamps to UTC; interpret naive timestamps as IST."""
    if ts.tzinfo is None:
        return ts.replace(tzinfo=IST).astimezone(UTC)
    return ts.astimezone(UTC)


def compute_candle_close_time(open_time_utc: datetime, interval: CandleInterval) -> datetime:
    """Compute canonical bar close timestamp in UTC."""
    minutes = INTERVAL_DURATION_MINUTES[interval]
    return open_time_utc + timedelta(minutes=minutes)


def _quantize_positive_price(value: Decimal, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise ValueError(f"{field} must be a Decimal.")
    if not value.is_finite():
        raise ValueError(f"{field} must be finite.")
    quantized = parse_money_amount(value)
    if quantized <= Decimal("0"):
        raise ValueError(f"{field} must be strictly positive.")
    return quantized


def _quantize_optional_price(value: Decimal | None, field: str) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite():
        raise ValueError(f"{field} must be finite.")
    quantized = parse_money_amount(value)
    if quantized < Decimal("0"):
        raise ValueError(f"{field} must not be negative.")
    return quantized


def _quantize_optional_signed(value: Decimal | None, field: str) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite():
        raise ValueError(f"{field} must be finite.")
    return value.quantize(MONEY_SCALE)


def validate_and_deduplicate_candles(raw_candles: list[RawCandle]) -> CandleValidationResult:
    """Validate OHLCV invariants and deduplicate by (exchange, symbol, interval, open_time).

    When duplicate timestamps occur within the same batch, the latest record in the batch
    wins (preserving corrections/revised closes) and `duplicates_collapsed` tracks the count.
    """
    deduped: dict[tuple[str, str, CandleInterval, datetime], ValidatedCandle] = {}
    rejected: list[RejectedRecord] = []
    duplicates_collapsed = 0

    for raw in raw_candles:
        ts_str = raw.open_time.isoformat()
        try:
            open_time_utc = _ensure_utc(raw.open_time)
            open_p = _quantize_positive_price(raw.open, "open")
            high_p = _quantize_positive_price(raw.high, "high")
            low_p = _quantize_positive_price(raw.low, "low")
            close_p = _quantize_positive_price(raw.close, "close")

            if raw.volume < 0:
                raise ValueError("volume must not be negative.")
            if high_p < low_p:
                raise ValueError("high must be >= low.")
            if high_p < max(open_p, close_p):
                raise ValueError("high must be >= max(open, close).")
            if low_p > min(open_p, close_p):
                raise ValueError("low must be <= min(open, close).")

            candle = ValidatedCandle(
                symbol=raw.symbol.upper(),
                exchange=raw.exchange.upper(),
                interval=raw.interval,
                open_time=open_time_utc,
                close_time=compute_candle_close_time(open_time_utc, raw.interval),
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=raw.volume,
                provider=raw.provider,
            )
        except ValueError as exc:
            rejected.append(RejectedRecord(symbol=raw.symbol, reason=str(exc), timestamp=ts_str))
            continue

        key = (candle.exchange, candle.symbol, candle.interval, candle.open_time)
        if key in deduped:
            duplicates_collapsed += 1
        deduped[key] = candle

    accepted = sorted(deduped.values(), key=lambda c: (c.exchange, c.symbol, c.open_time))
    return CandleValidationResult(
        accepted=accepted,
        rejected=rejected,
        duplicates_collapsed=duplicates_collapsed,
    )


def evaluate_quote_freshness(
    *,
    source_timestamp: datetime | None,
    fetched_at: datetime,
    now_utc: datetime,
    calendar: NSEMarketCalendar,
    max_age_seconds: int,
) -> FreshnessEvaluation:
    """Evaluate quote freshness relative to NSE trading hours.

    When NSE is open, a quote older than `max_age_seconds` is marked stale.
    When NSE is closed (weekend, holiday, after-hours), quotes from the most recent
    completed trading session remain fresh so closed-market sessions don't false-alarm.
    """
    ref_ts = (
        _ensure_utc(source_timestamp)
        if source_timestamp is not None
        else _ensure_utc(fetched_at)
    )
    now = _ensure_utc(now_utc)
    age_seconds = max(0.0, (now - ref_ts).total_seconds())

    session = calendar.session_status(now)
    if session.is_market_open:
        if age_seconds > max_age_seconds:
            return FreshnessEvaluation(
                is_stale=True,
                age_seconds=round(age_seconds, 2),
                reason=f"Quote age {int(age_seconds)}s exceeds live limit {max_age_seconds}s.",
            )
        return FreshnessEvaluation(
            is_stale=False,
            age_seconds=round(age_seconds, 2),
            reason="Quote is fresh for active NSE session.",
        )

    last_session_date = session.last_trading_day
    ref_date_ist = ref_ts.astimezone(IST).date()
    if ref_date_ist >= last_session_date:
        return FreshnessEvaluation(
            is_stale=False,
            age_seconds=round(age_seconds, 2),
            reason=(
                f"Market closed; quote matches last trading day "
                f"({last_session_date.isoformat()})."
            ),
        )
    return FreshnessEvaluation(
        is_stale=True,
        age_seconds=round(age_seconds, 2),
        reason=(
            f"Quote from {ref_date_ist.isoformat()} is older than last trading day "
            f"({last_session_date.isoformat()})."
        ),
    )


def evaluate_candle_freshness(
    *,
    latest_open_time: datetime | None,
    interval: CandleInterval,
    now_utc: datetime,
    calendar: NSEMarketCalendar,
    daily_max_age_days: int,
    intraday_max_age_seconds: int,
) -> FreshnessEvaluation:
    """Evaluate freshness of the most recent stored OHLCV bar for an instrument."""
    if latest_open_time is None:
        return FreshnessEvaluation(is_stale=True, age_seconds=None, reason="No candles stored.")

    latest_utc = _ensure_utc(latest_open_time)
    now = _ensure_utc(now_utc)
    age_seconds = max(0.0, (now - latest_utc).total_seconds())
    session = calendar.session_status(now)

    if interval == CandleInterval.ONE_DAY:
        latest_day = latest_utc.astimezone(IST).date()
        expected_day = session.last_trading_day
        # Allow a configurable calendar-day buffer for evening EOD settlement / holidays.
        day_gap = (expected_day - latest_day).days
        if day_gap <= 0:
            return FreshnessEvaluation(
                is_stale=False,
                age_seconds=round(age_seconds, 2),
                reason=f"Daily candles current through {latest_day.isoformat()}.",
            )
        if day_gap <= daily_max_age_days and not session.is_market_open:
            return FreshnessEvaluation(
                is_stale=False,
                age_seconds=round(age_seconds, 2),
                reason=(
                    f"Latest daily bar {latest_day.isoformat()} within "
                    f"{daily_max_age_days}d buffer."
                ),
            )
        return FreshnessEvaluation(
            is_stale=True,
            age_seconds=round(age_seconds, 2),
            reason=(
                f"Latest daily bar {latest_day.isoformat()} behind expected "
                f"{expected_day.isoformat()}."
            ),
        )

    # Intraday intervals
    if session.is_market_open:
        if age_seconds > intraday_max_age_seconds:
            return FreshnessEvaluation(
                is_stale=True,
                age_seconds=round(age_seconds, 2),
                reason=(
                    f"Intraday bar age {int(age_seconds)}s exceeds "
                    f"{intraday_max_age_seconds}s threshold."
                ),
            )
        return FreshnessEvaluation(
            is_stale=False,
            age_seconds=round(age_seconds, 2),
            reason="Intraday candles are fresh for active NSE session.",
        )

    latest_day = latest_utc.astimezone(IST).date()
    if latest_day >= session.last_trading_day:
        return FreshnessEvaluation(
            is_stale=False,
            age_seconds=round(age_seconds, 2),
            reason=f"Market closed; intraday bars cover {session.last_trading_day.isoformat()}.",
        )
    return FreshnessEvaluation(
        is_stale=True,
        age_seconds=round(age_seconds, 2),
        reason=(
            f"Intraday bars end on {latest_day.isoformat()}, behind "
            f"last trading day {session.last_trading_day.isoformat()}."
        ),
    )


def validate_quotes(
    raw_quotes: list[RawQuote],
    *,
    now_utc: datetime,
    calendar: NSEMarketCalendar,
    max_age_seconds: int,
) -> QuoteValidationResult:
    """Validate quote fields and evaluate freshness for each quote."""
    accepted: list[ValidatedQuote] = []
    rejected: list[RejectedRecord] = []

    for raw in raw_quotes:
        ts_str = raw.source_timestamp.isoformat() if raw.source_timestamp else None
        try:
            ltp = _quantize_positive_price(raw.ltp, "ltp")
            open_p = _quantize_optional_price(raw.open, "open")
            high_p = _quantize_optional_price(raw.high, "high")
            low_p = _quantize_optional_price(raw.low, "low")
            close_p = _quantize_optional_price(raw.close, "close")
            net_change = _quantize_optional_signed(raw.net_change, "net_change")
            pct_change = _quantize_optional_signed(raw.percent_change, "percent_change")

            if raw.volume is not None and raw.volume < 0:
                raise ValueError("volume must not be negative.")
            if high_p is not None and low_p is not None and high_p < low_p:
                raise ValueError("high must be >= low.")

            source_ts_utc = _ensure_utc(raw.source_timestamp) if raw.source_timestamp else None
            fetched_utc = _ensure_utc(raw.fetched_at)
            freshness = evaluate_quote_freshness(
                source_timestamp=source_ts_utc,
                fetched_at=fetched_utc,
                now_utc=now_utc,
                calendar=calendar,
                max_age_seconds=max_age_seconds,
            )

            accepted.append(
                ValidatedQuote(
                    symbol=raw.symbol.upper(),
                    exchange=raw.exchange.upper(),
                    provider=raw.provider,
                    ltp=ltp,
                    open=open_p,
                    high=high_p,
                    low=low_p,
                    close=close_p,
                    volume=raw.volume,
                    net_change=net_change,
                    percent_change=pct_change,
                    source_timestamp=source_ts_utc,
                    fetched_at=fetched_utc,
                    is_stale=freshness.is_stale,
                    freshness_reason=freshness.reason,
                )
            )
        except ValueError as exc:
            rejected.append(RejectedRecord(symbol=raw.symbol, reason=str(exc), timestamp=ts_str))

    return QuoteValidationResult(accepted=accepted, rejected=rejected)
