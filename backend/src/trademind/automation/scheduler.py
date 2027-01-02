"""Market-aware scheduling helpers anchored to NSEMarketCalendar and Asia/Kolkata (IST)."""

from datetime import UTC, date, datetime, time

from trademind.automation.models import AutomationJobType
from trademind.market_data.calendar import (
    IST,
    NSE_PRE_OPEN_START,
    NSE_SESSION_CLOSE,
    NSEMarketCalendar,
)


def to_utc(ts: datetime | None) -> datetime:
    if ts is None:
        return datetime.now(UTC)
    return ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)


def to_ist(ts: datetime | None) -> datetime:
    return to_utc(ts).astimezone(IST)


def ist_date(ts: datetime | None = None) -> date:
    return to_ist(ts).date()


def current_time_bucket(ts: datetime, interval_seconds: int) -> datetime:
    """Floor a timestamp to a deterministic UTC bucket aligned to `interval_seconds`."""
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be strictly positive.")
    epoch = int(to_utc(ts).timestamp())
    floored = epoch - (epoch % interval_seconds)
    return datetime.fromtimestamp(floored, tz=UTC)


def build_idempotency_key(
    job_type: AutomationJobType,
    scheduled_for: datetime,
    *,
    suffix: str | None = None,
) -> str:
    """Build a deterministic, IST-scoped idempotency key for scheduled tasks."""
    ist_ts = to_ist(scheduled_for)
    if job_type in {AutomationJobType.DAILY_REPORT, AutomationJobType.PRE_OPEN_SYNC}:
        stamp = ist_ts.strftime("%Y-%m-%d")
    else:
        stamp = ist_ts.strftime("%Y-%m-%dT%H:%M:%S%z")
    base = f"{job_type.value}:{stamp}"
    return f"{base}:{suffix}" if suffix else base


def is_market_data_window(calendar: NSEMarketCalendar, now_utc: datetime) -> bool:
    """True on NSE trading days from pre-open (09:00 IST) through 15:40 IST (EOD flush)."""
    ist_now = to_ist(now_utc)
    if not calendar.is_trading_day(ist_now.date()):
        return False
    current_t = ist_now.timetz().replace(tzinfo=None)
    eod_flush = time(NSE_SESSION_CLOSE.hour, min(NSE_SESSION_CLOSE.minute + 10, 59))
    return NSE_PRE_OPEN_START <= current_t <= eod_flush


def is_strategy_window(calendar: NSEMarketCalendar, now_utc: datetime) -> bool:
    """True strictly during NSE continuous trading session (09:15–15:30 IST)."""
    return calendar.session_status(to_utc(now_utc)).is_market_open


def is_pre_open_window(
    calendar: NSEMarketCalendar,
    now_utc: datetime,
    *,
    hour_ist: int,
    minute_ist: int,
    tolerance_minutes: int = 15,
) -> bool:
    """True on NSE trading days within [target, target + tolerance] in IST."""
    ist_now = to_ist(now_utc)
    if not calendar.is_trading_day(ist_now.date()):
        return False
    target_minutes = hour_ist * 60 + minute_ist
    now_minutes = ist_now.hour * 60 + ist_now.minute
    return target_minutes <= now_minutes <= target_minutes + tolerance_minutes


def is_daily_report_due(
    calendar: NSEMarketCalendar,
    now_utc: datetime,
    *,
    hour_ist: int,
    minute_ist: int,
) -> bool:
    """True on NSE trading days at or after the configured IST daily report time."""
    ist_now = to_ist(now_utc)
    if not calendar.is_trading_day(ist_now.date()):
        return False
    return (ist_now.hour, ist_now.minute) >= (hour_ist, minute_ist)
