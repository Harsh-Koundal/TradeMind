"""Tests for the NSE market calendar (IST session bounds & official holidays)."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

from trademind.market_data.calendar import IST, NSEMarketCalendar


def test_official_holidays_and_weekends_are_non_trading_days() -> None:
    cal = NSEMarketCalendar()
    # 2026 Republic Day (NSE/CMTR/71775)
    assert cal.is_trading_day(date(2026, 1, 26)) is False
    assert cal.holiday_name(date(2026, 1, 26)) == "Republic Day"
    # 2027 Good Friday (NSE/CMTR/78111)
    assert cal.is_trading_day(date(2027, 3, 26)) is False
    assert cal.holiday_name(date(2027, 3, 26)) == "Good Friday"
    # Weekend
    assert cal.is_trading_day(date(2027, 1, 2)) is False  # Saturday
    assert cal.is_trading_day(date(2027, 1, 3)) is False  # Sunday
    # Regular weekday (Friday 2027-01-01 is a normal NSE trading day)
    assert cal.is_trading_day(date(2027, 1, 1)) is True


def test_session_status_open_pre_open_and_closed() -> None:
    cal = NSEMarketCalendar()

    pre_open = datetime(2027, 1, 1, 9, 5, tzinfo=IST).astimezone(UTC)
    info_pre = cal.session_status(pre_open)
    assert info_pre.is_trading_day is True
    assert info_pre.is_pre_open is True
    assert info_pre.is_market_open is False
    assert info_pre.last_trading_day == date(2026, 12, 31)

    during_session = datetime(2027, 1, 1, 11, 30, tzinfo=IST).astimezone(UTC)
    info_open = cal.session_status(during_session)
    assert info_open.is_market_open is True
    assert info_open.is_pre_open is False
    assert info_open.last_trading_day == date(2027, 1, 1)

    after_close = datetime(2027, 1, 1, 16, 0, tzinfo=IST).astimezone(UTC)
    info_closed = cal.session_status(after_close)
    assert info_closed.is_market_open is False
    assert info_closed.last_trading_day == date(2027, 1, 1)
    assert info_closed.next_trading_day == date(2027, 1, 4)


def test_trading_days_between_skips_holidays_and_weekends() -> None:
    cal = NSEMarketCalendar()
    days = cal.trading_days_between(date(2027, 3, 25), date(2027, 3, 29))
    # 25 Thu (open), 26 Fri (Good Friday), 27 Sat, 28 Sun, 29 Mon (open)
    assert days == [date(2027, 3, 25), date(2027, 3, 29)]


def test_custom_holidays_file_override(tmp_path: Path) -> None:
    override_file = tmp_path / "holidays.json"
    override_file.write_text(
        json.dumps({"2027-01-04": "Special Exchange Closure"}),
        encoding="utf-8",
    )
    cal = NSEMarketCalendar(holidays_file=override_file)
    assert cal.is_trading_day(date(2027, 1, 4)) is False
    assert cal.holiday_name(date(2027, 1, 4)) == "Special Exchange Closure"
