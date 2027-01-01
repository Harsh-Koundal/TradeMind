"""NSE (National Stock Exchange of India) market calendar.

Official trading holiday references:
- 2026: Circular NSE/CMTR/71775 (dated December 12, 2025)
- 2027: Circular NSE/CMTR/78111 (dated December 22, 2026)

Special Muhurat Trading sessions are noted in descriptions; standard continuous
equity session hours are 09:15 to 15:30 IST (Asia/Kolkata). Additional years or
overrides can be loaded from a JSON file via `NSE_HOLIDAYS_FILE`.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
NSE_PRE_OPEN_START = time(9, 0)
NSE_SESSION_OPEN = time(9, 15)
NSE_SESSION_CLOSE = time(15, 30)

# Official weekday market-closed holidays for Capital Market / Equity segment.
OFFICIAL_NSE_HOLIDAYS: dict[date, str] = {
    # 2026 — NSE/CMTR/71775
    date(2026, 1, 26): "Republic Day",
    date(2026, 3, 3): "Holi",
    date(2026, 3, 26): "Shri Ram Navami",
    date(2026, 3, 31): "Shri Mahavir Jayanti",
    date(2026, 4, 3): "Good Friday",
    date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2026, 5, 1): "Maharashtra Day",
    date(2026, 5, 28): "Bakri Id",
    date(2026, 6, 26): "Muharram",
    date(2026, 9, 14): "Ganesh Chaturthi",
    date(2026, 10, 2): "Mahatma Gandhi Jayanti",
    date(2026, 10, 20): "Dussehra",
    date(2026, 11, 10): "Diwali-Balipratipada",
    date(2026, 11, 24): "Prakash Gurpurb Sri Guru Nanak Dev",
    date(2026, 12, 25): "Christmas",
    # 2027 — NSE/CMTR/78111
    date(2027, 1, 26): "Republic Day",
    date(2027, 3, 10): "Id-Ul-Fitr (Ramadan Eid)",
    date(2027, 3, 22): "Holi",
    date(2027, 3, 26): "Good Friday",
    date(2027, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2027, 4, 15): "Shri Ram Navami",
    date(2027, 4, 19): "Shri Mahavir Jayanti",
    date(2027, 5, 17): "Bakri Id",
    date(2027, 6, 16): "Muharram",
    date(2027, 10, 29): "Diwali Laxmi Pujan (Muhurat Trading TBD)",
}

SUPPORTED_CALENDAR_YEARS = frozenset({2026, 2027})


@dataclass(frozen=True)
class SessionInfo:
    """Computed NSE trading session status for a specific UTC/IST timestamp."""

    as_of_utc: datetime
    as_of_ist: datetime
    session_date: date
    is_trading_day: bool
    is_market_open: bool
    is_pre_open: bool
    holiday_name: str | None
    session_open_utc: datetime | None
    session_close_utc: datetime | None
    last_trading_day: date
    next_trading_day: date


def load_holidays_from_file(path: str | Path) -> dict[date, str]:
    """Load holiday date -> description mappings from a JSON file."""
    file_path = Path(path)
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("NSE holidays JSON file must be an object mapping YYYY-MM-DD to name.")
    result: dict[date, str] = {}
    for key, value in raw.items():
        parsed_date = date.fromisoformat(str(key))
        result[parsed_date] = str(value).strip() or "Holiday"
    return result


class NSEMarketCalendar:
    """Exchange calendar for NSE India equity cash market."""

    def __init__(
        self,
        holidays: dict[date, str] | None = None,
        *,
        holidays_file: str | Path | None = None,
    ) -> None:
        merged = dict(OFFICIAL_NSE_HOLIDAYS)
        if holidays_file is not None:
            merged.update(load_holidays_from_file(holidays_file))
        if holidays is not None:
            merged.update(holidays)
        self._holidays = merged

    def holiday_name(self, day: date) -> str | None:
        """Return the official holiday name for a date, or None."""
        return self._holidays.get(day)

    def is_holiday(self, day: date) -> bool:
        """Return True if the date is a configured NSE weekday holiday."""
        return day in self._holidays

    def is_trading_day(self, day: date) -> bool:
        """Return True when NSE equity continuous trading is scheduled."""
        if day.weekday() >= 5:  # Saturday=5, Sunday=6
            return False
        return day not in self._holidays

    def session_bounds_utc(self, day: date) -> tuple[datetime, datetime] | None:
        """Return (open_utc, close_utc) for a trading day, or None if closed."""
        if not self.is_trading_day(day):
            return None
        open_ist = datetime.combine(day, NSE_SESSION_OPEN, tzinfo=IST)
        close_ist = datetime.combine(day, NSE_SESSION_CLOSE, tzinfo=IST)
        return open_ist.astimezone(UTC), close_ist.astimezone(UTC)

    def previous_trading_day(self, day: date, *, inclusive: bool = False) -> date:
        """Return the most recent NSE trading day strictly before (or on) `day`."""
        cursor = day if inclusive else day - timedelta(days=1)
        for _ in range(30):
            if self.is_trading_day(cursor):
                return cursor
            cursor -= timedelta(days=1)
        raise RuntimeError(f"Could not find a trading day within 30 days before {day}.")

    def next_trading_day(self, day: date, *, inclusive: bool = False) -> date:
        """Return the next NSE trading day strictly after (or on) `day`."""
        cursor = day if inclusive else day + timedelta(days=1)
        for _ in range(30):
            if self.is_trading_day(cursor):
                return cursor
            cursor += timedelta(days=1)
        raise RuntimeError(f"Could not find a trading day within 30 days after {day}.")

    def trading_days_between(self, start: date, end: date) -> list[date]:
        """Return ordered NSE trading days in [start, end] inclusive."""
        if end < start:
            raise ValueError("end date must be on or after start date.")
        days: list[date] = []
        cursor = start
        while cursor <= end:
            if self.is_trading_day(cursor):
                days.append(cursor)
            cursor += timedelta(days=1)
        return days

    def upcoming_holidays(self, from_date: date, *, limit: int = 10) -> list[tuple[date, str]]:
        """Return up to `limit` holidays on or after `from_date`."""
        bounded_limit = max(0, min(limit, 50))
        items = sorted(
            (day, name) for day, name in self._holidays.items() if day >= from_date
        )
        return items[:bounded_limit]

    def session_status(self, at: datetime | None = None) -> SessionInfo:
        """Evaluate NSE market open/closed state for the given timestamp."""
        ref_utc = (at or datetime.now(UTC)).astimezone(UTC)
        ref_ist = ref_utc.astimezone(IST)
        today = ref_ist.date()
        is_td = self.is_trading_day(today)
        bounds = self.session_bounds_utc(today)

        current_time = ref_ist.timetz().replace(tzinfo=None)
        is_pre_open = is_td and (NSE_PRE_OPEN_START <= current_time < NSE_SESSION_OPEN)
        is_open = is_td and (NSE_SESSION_OPEN <= current_time < NSE_SESSION_CLOSE)

        if is_td and current_time >= NSE_SESSION_OPEN:
            last_td = today
        else:
            last_td = self.previous_trading_day(today, inclusive=False)

        next_td = self.next_trading_day(today, inclusive=False)

        return SessionInfo(
            as_of_utc=ref_utc,
            as_of_ist=ref_ist,
            session_date=today,
            is_trading_day=is_td,
            is_market_open=is_open,
            is_pre_open=is_pre_open,
            holiday_name=self.holiday_name(today),
            session_open_utc=bounds[0] if bounds else None,
            session_close_utc=bounds[1] if bounds else None,
            last_trading_day=last_td,
            next_trading_day=next_td,
        )
