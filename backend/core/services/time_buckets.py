"""Reporting-timezone helpers for hourly production buckets.

All timestamps are stored timezone-aware (UTC in the database). Hour buckets
are aligned to the local hours of ``settings.PRODUCTION_REPORTING_TIMEZONE``
and are half-open intervals: ``[hour_bucket_start, hour_bucket_end)``.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

ONE_HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class HourBucket:
    production_date: date
    start: datetime
    end: datetime


def reporting_timezone() -> ZoneInfo:
    return ZoneInfo(settings.PRODUCTION_REPORTING_TIMEZONE)


def hour_bucket_for(moment: datetime, tz: ZoneInfo | None = None) -> HourBucket:
    """Return the local production date and the UTC bounds of the hour containing ``moment``."""
    if moment is None or timezone.is_naive(moment):
        raise ValueError("Production timestamps must be timezone-aware.")
    tz = tz or reporting_timezone()
    local = moment.astimezone(tz)
    # replace() keeps the fold attribute, so repeated local hours at a DST
    # fall-back transition still resolve to the correct absolute instant.
    start = local.replace(minute=0, second=0, microsecond=0).astimezone(dt_timezone.utc)
    return HourBucket(production_date=local.date(), start=start, end=start + ONE_HOUR)


def local_day_bounds(first_day: date, last_day: date, tz: ZoneInfo | None = None) -> tuple[datetime, datetime]:
    """UTC bounds covering local calendar days ``first_day``..``last_day`` inclusive (half-open)."""
    tz = tz or reporting_timezone()
    start = datetime.combine(first_day, time.min, tzinfo=tz).astimezone(dt_timezone.utc)
    end = datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=tz).astimezone(dt_timezone.utc)
    return start, end


def hour_starts_between(start: datetime, end: datetime):
    """Yield every UTC hour-bucket start in ``[start, end)``."""
    current = start
    while current < end:
        yield current
        current += ONE_HOUR


def local_today(tz: ZoneInfo | None = None) -> date:
    return timezone.now().astimezone(tz or reporting_timezone()).date()
