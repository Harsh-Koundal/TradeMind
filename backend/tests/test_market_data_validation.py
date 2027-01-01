"""Tests for OHLCV validation, deduplication, and market-aware freshness checks."""

from datetime import UTC, datetime
from decimal import Decimal

from trademind.domain.enums import CandleInterval, MarketDataProviderName
from trademind.market_data.calendar import IST, NSEMarketCalendar
from trademind.market_data.provider import RawCandle, RawQuote
from trademind.market_data.validation import (
    evaluate_candle_freshness,
    evaluate_quote_freshness,
    validate_and_deduplicate_candles,
    validate_quotes,
)


def _raw_candle(
    ts: datetime,
    *,
    o: str = "100.00",
    h: str = "105.00",
    lo: str = "99.00",
    c: str = "103.00",
    v: int = 1000,
) -> RawCandle:
    return RawCandle(
        symbol="RELIANCE",
        exchange="NSE",
        interval=CandleInterval.ONE_DAY,
        open_time=ts,
        open=Decimal(o),
        high=Decimal(h),
        low=Decimal(lo),
        close=Decimal(c),
        volume=v,
        provider=MarketDataProviderName.FIXTURE,
    )


def test_validate_and_deduplicate_candles_rejects_bad_bars_and_collapses_dupes() -> None:
    t1 = datetime(2027, 1, 1, 0, 0, tzinfo=IST)
    t2 = datetime(2026, 12, 31, 0, 0, tzinfo=IST)

    batch = [
        _raw_candle(t1, c="102.00"),
        _raw_candle(t1, c="103.50"),  # duplicate timestamp -> latest wins
        _raw_candle(t2, h="98.00", lo="99.00"),  # invalid: high < low
        _raw_candle(t2, h="101.00", o="102.00"),  # invalid: high < open
        _raw_candle(t2, v=-5),  # invalid: negative volume
        _raw_candle(t2, o="0"),  # invalid: non-positive price
    ]
    result = validate_and_deduplicate_candles(batch)
    assert len(result.accepted) == 1
    assert result.accepted[0].close == Decimal("103.5000")
    assert result.accepted[0].open_time.tzinfo == UTC
    assert result.duplicates_collapsed == 1
    assert len(result.rejected) == 4


def test_quote_freshness_respects_nse_market_hours() -> None:
    cal = NSEMarketCalendar()
    during_open = datetime(2027, 1, 1, 11, 0, tzinfo=IST).astimezone(UTC)
    fresh_ts = datetime(2027, 1, 1, 10, 59, tzinfo=IST).astimezone(UTC)
    stale_ts = datetime(2027, 1, 1, 10, 50, tzinfo=IST).astimezone(UTC)

    assert not evaluate_quote_freshness(
        source_timestamp=fresh_ts,
        fetched_at=during_open,
        now_utc=during_open,
        calendar=cal,
        max_age_seconds=120,
    ).is_stale
    assert evaluate_quote_freshness(
        source_timestamp=stale_ts,
        fetched_at=during_open,
        now_utc=during_open,
        calendar=cal,
        max_age_seconds=120,
    ).is_stale

    # Weekend: Friday close quote remains fresh
    saturday = datetime(2027, 1, 2, 12, 0, tzinfo=IST).astimezone(UTC)
    friday_close = datetime(2027, 1, 1, 15, 29, tzinfo=IST).astimezone(UTC)
    old_quote = datetime(2026, 12, 30, 15, 29, tzinfo=IST).astimezone(UTC)
    assert not evaluate_quote_freshness(
        source_timestamp=friday_close,
        fetched_at=saturday,
        now_utc=saturday,
        calendar=cal,
        max_age_seconds=120,
    ).is_stale
    assert evaluate_quote_freshness(
        source_timestamp=old_quote,
        fetched_at=saturday,
        now_utc=saturday,
        calendar=cal,
        max_age_seconds=120,
    ).is_stale


def test_validate_quotes_rejects_invalid_ltp_and_evaluates_freshness() -> None:
    cal = NSEMarketCalendar()
    now = datetime(2027, 1, 1, 12, 0, tzinfo=IST).astimezone(UTC)
    res = validate_quotes(
        [
            RawQuote(
                symbol="TCS",
                exchange="NSE",
                provider=MarketDataProviderName.FIXTURE,
                ltp=Decimal("3825.50"),
                source_timestamp=now,
                fetched_at=now,
            ),
            RawQuote(
                symbol="BAD",
                exchange="NSE",
                provider=MarketDataProviderName.FIXTURE,
                ltp=Decimal("-10.00"),
                source_timestamp=now,
                fetched_at=now,
            ),
        ],
        now_utc=now,
        calendar=cal,
        max_age_seconds=120,
    )
    assert len(res.accepted) == 1
    assert res.accepted[0].ltp == Decimal("3825.5000")
    assert res.accepted[0].is_stale is False
    assert len(res.rejected) == 1


def test_candle_freshness_handles_empty_and_intraday() -> None:
    cal = NSEMarketCalendar()
    now = datetime(2027, 1, 1, 12, 0, tzinfo=IST).astimezone(UTC)
    empty = evaluate_candle_freshness(
        latest_open_time=None,
        interval=CandleInterval.ONE_DAY,
        now_utc=now,
        calendar=cal,
        daily_max_age_days=4,
        intraday_max_age_seconds=900,
    )
    assert empty.is_stale is True
    assert empty.age_seconds is None

    stale_intra = evaluate_candle_freshness(
        latest_open_time=datetime(2027, 1, 1, 11, 0, tzinfo=IST).astimezone(UTC),
        interval=CandleInterval.FIVE_MINUTE,
        now_utc=now,
        calendar=cal,
        daily_max_age_days=4,
        intraday_max_age_seconds=900,
    )
    assert stale_intra.is_stale is True
