"""IST timezone utilities and RBI SOP deadline calculations."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class DayCounting(StrEnum):
    """SOP day-counting mode (configurable per I-01)."""

    CALENDAR_DAYS_IST = "CALENDAR_DAYS_IST"
    ELAPSED_24H = "ELAPSED_24H"


def ensure_utc(dt: datetime) -> datetime:
    """Validate that a datetime is timezone-aware and convert it to UTC."""
    if dt.tzinfo is None:
        msg = "Naive datetime is not permitted"
        raise ValueError(msg)
    return dt.astimezone(UTC)


def date_ist(dt: datetime) -> date:
    """Return the calendar date in Asia/Kolkata for a timezone-aware datetime."""
    return ensure_utc(dt).astimezone(IST).date()


def eod_ist(d: date) -> datetime:
    """Return 23:59:59.999 IST on date d converted to UTC."""
    return datetime.combine(d, time(23, 59, 59, 999000), IST).astimezone(UTC)


def sod_ist(d: date) -> datetime:
    """Return 00:00:00 IST on date d converted to UTC."""
    return datetime.combine(d, time(0, 0, 0), IST).astimezone(UTC)


def deadline(start: datetime, days: int, mode: DayCounting = DayCounting.CALENDAR_DAYS_IST) -> datetime:
    """Compute SOP deadline n days from start under the configured day-counting mode."""
    start_utc = ensure_utc(start)
    if mode is DayCounting.CALENDAR_DAYS_IST:
        return eod_ist(date_ist(start_utc) + timedelta(days=days))
    return start_utc + timedelta(days=days)


def notice_due(at: datetime, has_digital_contact: bool, *, digital_sla_minutes: int = 5) -> datetime:
    """Compute notice due time: digital SLA minutes if digital contact exists, else EOD next IST day."""
    at_utc = ensure_utc(at)
    if has_digital_contact:
        return at_utc + timedelta(minutes=digital_sla_minutes)
    return eod_ist(date_ist(at_utc) + timedelta(days=1))
