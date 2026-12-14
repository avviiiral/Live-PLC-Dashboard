"""Effective station production schedule and the schedule-aware idle clock.

A station is monitored for production inactivity only during eligible
operating time: an enabled shift on one of its working days, outside that
shift's enabled breaks and outside station maintenance, evaluated in the plant
timezone (``PRODUCTION_REPORTING_TIMEZONE``). The idle clock is the eligible
time accumulated since the station's latest PASS/FAIL result, and the station
is IDLE once its configured station-level timeout in minutes has elapsed.

The dashboard status endpoint and the push-notification dispatcher both use
``evaluate_station`` so their status and timing cannot diverge.
"""

import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Prefetch
from django.utils import timezone

from core.models import ConfigurationMode, ProductionShift, ShiftBreak
from core.services.time_buckets import reporting_timezone

REPEAT_NOTIFICATION_SECONDS = 120
# A due time is searched this far ahead; a schedule without a shift in that window never comes due.
SEARCH_HORIZON = timedelta(days=366)
WEEKDAYS = range(1, 8)  # ISO weekdays, Monday = 1
DAY_SECONDS = 86400
WEEK_SECONDS = 7 * DAY_SECONDS
MAX_SHIFTS = 24
MAX_BREAKS_PER_SHIFT = 12
TIME_PATTERN = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def idle_timeout_seconds(timeout_minutes):
    """Convert a positive station timeout in minutes to scheduled seconds."""
    if timeout_minutes is None:
        return None
    minutes = Decimal(str(timeout_minutes))
    if not minutes.is_finite() or minutes <= 0:
        return None
    return float(minutes * 60)


def days_to_mask(days):
    """Return the working-day bit mask (bit 0 = Monday) of ISO weekdays."""
    return sum(1 << (day - 1) for day in set(days))


def mask_to_days(mask):
    """Return the ISO weekdays set in a working-day bit mask."""
    return [day for day in WEEKDAYS if mask & (1 << (day - 1))]


@dataclass(frozen=True)
class Break:
    """An enabled break of a shift, in plant-local wall-clock time."""

    name: str
    start: time
    end: time


@dataclass(frozen=True)
class Shift:
    """An enabled shift; ``days`` are ISO weekdays of the day the shift starts."""

    name: str
    start: time
    end: time
    days: frozenset
    breaks: tuple = ()


def _instant(day: date, clock: time, tz: ZoneInfo) -> datetime:
    # Wall-clock time to UTC; a nonexistent DST time resolves with fold=0.
    return datetime.combine(day, clock, tzinfo=tz).astimezone(UTC)


def _occurrences(shifts, tz, day):
    """Yield ``(shift, start, end, breaks)`` in UTC for shifts starting on local ``day``."""
    next_day = day + timedelta(days=1)
    for shift in sorted(shifts, key=lambda item: item.start):
        if day.isoweekday() not in shift.days:
            continue
        start = _instant(day, shift.start, tz)
        # end <= start continues into the next day; end == start is a 24-hour shift.
        end = _instant(next_day if shift.end <= shift.start else day, shift.end, tz)
        breaks = [
            (
                item,
                _instant(next_day if item.start < shift.start else day, item.start, tz),
                _instant(next_day if item.end <= shift.start else day, item.end, tz),
            )
            for item in shift.breaks
        ]
        yield shift, start, end, breaks


def _subtract(start, end, cuts):
    """Return ``[start, end)`` minus the union of ``cuts`` as ordered pieces."""
    pieces, cursor = [], start
    for cut_start, cut_end in sorted(cuts):
        if cut_end <= cursor or cut_start >= end:
            continue
        if cut_start > cursor:
            pieces.append((cursor, cut_start))
        cursor = max(cursor, cut_end)
    if cursor < end:
        pieces.append((cursor, end))
    return pieces


def eligible_intervals(shifts, tz, start, end, exclusions=()):
    """Yield the UTC intervals in ``[start, end)`` during which the idle clock runs.

    Parameters
    ----------
    shifts : sequence of Shift
        Enabled shifts with their enabled breaks; enabled shifts must not overlap.
    tz : zoneinfo.ZoneInfo
        Plant timezone the shift and break times are expressed in.
    start, end : datetime
        Aware bounds of the evaluated period.
    exclusions : sequence of tuple of datetime, default=()
        Aware ``(start, end)`` periods that never count, such as maintenance.

    Yields
    ------
    tuple of datetime
        Chronologically ordered ``(start, end)`` UTC intervals.
    """
    day = start.astimezone(tz).date() - timedelta(days=1)  # an overnight shift may cover start
    last_day = end.astimezone(tz).date()
    while day <= last_day:
        for _, shift_start, shift_end, breaks in _occurrences(shifts, tz, day):
            # Intersect the shift with the requested window before subtracting
            # breaks/maintenance. An inverted or zero-width interval must not
            # be passed to _subtract: its cursor can otherwise move backwards
            # and manufacture eligible seconds outside the shift.
            interval_start = max(shift_start, start)
            interval_end = min(shift_end, end)
            if interval_start >= interval_end:
                continue
            cuts = [(b_start, b_end) for _, b_start, b_end in breaks] + list(exclusions)
            yield from _subtract(interval_start, interval_end, cuts)
        day += timedelta(days=1)


def active_seconds(shifts, tz, start, end, exclusions=()):
    """Return the eligible operating seconds between ``start`` and ``end``.

    Parameters
    ----------
    shifts : sequence of Shift
        Enabled shifts, as for :func:`eligible_intervals`.
    tz : zoneinfo.ZoneInfo
        Plant timezone.
    start, end : datetime
        Aware bounds of the evaluated period.
    exclusions : sequence of tuple of datetime, default=()
        Periods that never count, such as maintenance.

    Returns
    -------
    float
        Seconds of eligible time; overlapping breaks and exclusions count once.
    """
    return sum((b - a).total_seconds() for a, b in eligible_intervals(shifts, tz, start, end, exclusions))


def moment_after(shifts, tz, start, seconds, until, exclusions=()):
    """Return when ``seconds`` of eligible time have accumulated after ``start``.

    Parameters
    ----------
    shifts : sequence of Shift
        Enabled shifts, as for :func:`eligible_intervals`.
    tz : zoneinfo.ZoneInfo
        Plant timezone.
    start : datetime
        Aware instant the accumulation starts from.
    seconds : float
        Positive amount of eligible time to accumulate.
    until : datetime
        Search limit.
    exclusions : sequence of tuple of datetime, default=()
        Periods that never count, such as maintenance.

    Returns
    -------
    datetime or None
        The UTC instant the amount is reached, or None when it is not reached before ``until``.
    """
    remaining = seconds
    for a, b in eligible_intervals(shifts, tz, start, until, exclusions):
        span = (b - a).total_seconds()
        if span >= remaining:
            return a + timedelta(seconds=remaining)
        remaining -= span
    return None


def schedule_state(shifts, tz, moment):
    """Return the ``(shift, break)`` in progress at ``moment``; ``(None, None)`` outside every shift."""
    day = moment.astimezone(tz).date()
    for candidate in (day - timedelta(days=1), day):
        for shift, start, end, breaks in _occurrences(shifts, tz, candidate):
            if start <= moment < end:
                return shift, next((item for item, b_start, b_end in breaks if b_start <= moment < b_end), None)
    return None, None


@dataclass(frozen=True)
class EffectiveConfig:
    """The cycle time and schedule a station actually uses, with their sources."""

    cycle_time_seconds: Decimal | None
    cycle_time_source: str  # "line" or "station"
    idle_timeout_minutes: Decimal | None
    schedule_source: str  # "line" or "station"
    shifts: tuple  # enabled shifts with their enabled breaks, by start time
    timezone: ZoneInfo

    @property
    def threshold_seconds(self):
        """Configured station idle timeout in seconds, or None when not configured."""
        return idle_timeout_seconds(self.idle_timeout_minutes)

    @property
    def issues(self):
        """Reasons idle monitoring cannot run for this configuration."""
        issues = []
        if self.threshold_seconds is None:
            issues.append("Idle timeout is not configured.")
        if not self.shifts:
            issues.append("No enabled shift is configured.")
        return issues


def schedule_prefetch():
    """Prefetch effective shifts and maintenance history for many stations."""
    shifts = ProductionShift.objects.prefetch_related("breaks")
    return [
        Prefetch("shifts", queryset=shifts),
        Prefetch("production_line__shifts", queryset=shifts),
        Prefetch("maintenance_intervals", to_attr="prefetched_maintenance_intervals"),
    ]



def _shift(record):
    return Shift(
        name=record.name, start=record.start_time, end=record.end_time,
        days=frozenset(mask_to_days(record.working_days)),
        breaks=tuple(
            Break(item.name, item.start_time, item.end_time) for item in record.breaks.all() if item.is_enabled
        ),
    )


def resolve_config(station):
    """Resolve the effective configuration of a station.

    Parameters
    ----------
    station : core.models.Station
        Station loaded with ``production_line`` and, for many stations, :func:`schedule_prefetch`.

    Returns
    -------
    EffectiveConfig
        Inherited values always come from the current line defaults.
    """
    custom_schedule = station.schedule_mode == ConfigurationMode.CUSTOM
    owner = station if custom_schedule else station.production_line
    return EffectiveConfig(
        cycle_time_seconds=station.effective_ideal_cycle_time_seconds,
        cycle_time_source="station" if station.cycle_time_mode == ConfigurationMode.CUSTOM else "line",
        idle_timeout_minutes=(
            Decimal(station.no_result_alert_threshold_seconds) / Decimal("60")
            if station.no_result_alert_threshold_seconds is not None else None
        ),
        schedule_source="station" if custom_schedule else "line",
        shifts=tuple(_shift(record) for record in owner.shifts.all() if record.is_enabled),
        timezone=reporting_timezone(),
    )


def _maintenance_records(station):
    """Return persisted maintenance episodes, falling back to legacy station fields."""
    records = getattr(station, "prefetched_maintenance_intervals", None)
    if records is None:
        manager = getattr(station, "maintenance_intervals", None)
        records = list(manager.all()) if manager is not None else []
    if records:
        return tuple((item.started_at, item.ended_at) for item in records)
    started = getattr(station, "maintenance_started_at", None)
    ended = getattr(station, "maintenance_until", None)
    return ((started, ended),) if started is not None else ()


def maintenance_windows(station, open_end=None):
    """Return maintenance intervals as half-open exclusion periods."""
    open_end = open_end or timezone.now()
    windows = []
    for started, ended in _maintenance_records(station):
        effective_end = ended or open_end
        if started < effective_end:
            windows.append((started, effective_end))
    return tuple(windows)


def maintenance_is_active(station, now):
    """Whether a persisted or legacy maintenance episode covers now."""
    return any(
        started <= now and (ended is None or now < ended)
        for started, ended in _maintenance_records(station)
    )


def daily_production_ideal_time(station, production_date):
    """Calculate local-day scheduled time, less breaks and recorded maintenance."""
    config = resolve_config(station)
    if not config.shifts:
        return {
            "scheduled_seconds": None,
            "maintenance_excluded_seconds": None,
            "ideal_seconds": None,
        }

    start = datetime.combine(production_date, time.min, tzinfo=config.timezone).astimezone(UTC)
    end = datetime.combine(production_date + timedelta(days=1), time.min, tzinfo=config.timezone).astimezone(UTC)
    scheduled = active_seconds(config.shifts, config.timezone, start, end)
    # For today, exclude only maintenance that has elapsed so far; do not
    # project an open maintenance interval into unelapsed future shift time.
    exclusion_end = min(timezone.now(), end)
    net = active_seconds(
        config.shifts, config.timezone, start, end,
        exclusions=maintenance_windows(station, open_end=exclusion_end),
    )
    return {
        "scheduled_seconds": round(scheduled, 3),
        "maintenance_excluded_seconds": round(max(0.0, scheduled - net), 3),
        "ideal_seconds": round(net, 3),
    }



def notifications_reached(active, threshold):
    """Return how many notifications are due after ``active`` idle seconds (first at the threshold)."""
    if active is None or threshold is None or active < threshold:
        return 0
    return math.floor((active - threshold) / REPEAT_NOTIFICATION_SECONDS) + 1


@dataclass(frozen=True)
class IdleEvaluation:
    """Status of one station at one instant.

    ``status`` is one of ``live``, ``idle``, ``maintenance``, ``outside_shift``,
    ``on_break``, ``no_data`` or ``not_configured``.
    """

    status: str
    config: EffectiveConfig
    last_result_at: datetime | None
    active_idle_seconds: float | None
    current_shift: Shift | None
    current_break: Break | None
    exclusions: tuple
    evaluated_at: datetime

    @property
    def monitoring_enabled(self):
        """True when idle time is tracked: configured, has a result and not under maintenance."""
        return self.active_idle_seconds is not None

    def due_at(self, target_seconds):
        """Return when the idle clock reaches ``target_seconds`` (past or future), or None."""
        if not self.monitoring_enabled:
            return None
        shifts, tz = self.config.shifts, self.config.timezone
        if self.active_idle_seconds >= target_seconds:
            return moment_after(shifts, tz, self.last_result_at, target_seconds, self.evaluated_at, self.exclusions)
        return moment_after(
            shifts, tz, self.evaluated_at, target_seconds - self.active_idle_seconds,
            self.evaluated_at + SEARCH_HORIZON, self.exclusions,
        )

    def next_notification_at(self):
        """Return when the next push notification of this idle episode becomes due."""
        threshold = self.config.threshold_seconds
        if not self.monitoring_enabled or threshold is None:
            return None
        reached = notifications_reached(self.active_idle_seconds, threshold)
        return self.due_at(threshold + reached * REPEAT_NOTIFICATION_SECONDS)


def evaluate_station(station, last_result_at, now, config=None):
    """Evaluate the production status of a station at ``now``.

    Parameters
    ----------
    station : core.models.Station
        Station with its maintenance window and schedule relations loaded.
    last_result_at : datetime or None
        Latest PASS/FAIL result of any PLC of the station.
    now : datetime
        Aware evaluation instant.
    config : EffectiveConfig, optional
        Pre-resolved configuration; resolved from ``station`` when omitted.

    Returns
    -------
    IdleEvaluation
        Status, accumulated idle time and the shift/break in progress.
    """
    config = config or resolve_config(station)
    exclusions = maintenance_windows(station, open_end=now)

    def result(status, active=None, shift=None, current_break=None):
        return IdleEvaluation(status, config, last_result_at, active, shift, current_break, exclusions, now)

    if maintenance_is_active(station, now):
        return result("maintenance")
    threshold = config.threshold_seconds
    if config.issues or threshold is None:  # a missing threshold is always one of the issues
        return result("not_configured")
    if last_result_at is None:
        return result("no_data")
    active = active_seconds(config.shifts, config.timezone, last_result_at, now, exclusions)
    shift, current_break = schedule_state(config.shifts, config.timezone, now)
    if shift is None:
        status = "outside_shift"
    elif current_break is not None:
        status = "on_break"
    else:
        status = "idle" if active >= threshold else "live"
    return result(status, active, shift, current_break)


class ScheduleError(ValueError):
    """Invalid schedule payload; ``messages`` lists every problem found."""

    def __init__(self, messages):
        super().__init__(" ".join(messages))
        self.messages = messages


def _seconds(clock):
    return clock.hour * 3600 + clock.minute * 60 + clock.second


def _after(clock, origin):
    """Seconds from ``origin`` forward to ``clock`` on a 24-hour dial, in [0, 86400)."""
    return (_seconds(clock) - _seconds(origin)) % DAY_SECONDS


def _overlaps(intervals):
    """Return True when two ``(start, end, owner)`` intervals of different owners overlap."""
    ordered = sorted(intervals)
    return any(
        b[0] < a[1] and a[2] != b[2]
        for index, a in enumerate(ordered)
        for b in ordered[index + 1:]
    )


def _text(item, key, label, errors):
    value = item.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100:
        errors.append(f"{label}: {key} must be 1-100 characters.")
        return None
    return value.strip()


def _clock(item, key, label, errors):
    value = item.get(key)
    if not isinstance(value, str) or not TIME_PATTERN.fullmatch(value.strip()):
        errors.append(f"{label}: {key} must be a time in HH:MM format.")
        return None
    return time.fromisoformat(value.strip())


def _flag(item, label, errors):
    value = item.get("is_enabled", True)
    if not isinstance(value, bool):
        errors.append(f"{label}: is_enabled must be true or false.")
    return value is True


def _breaks(raw, shift_label, start, end, errors):
    if raw is None:
        raw = []
    if not isinstance(raw, list) or len(raw) > MAX_BREAKS_PER_SHIFT:
        errors.append(f"{shift_label}: breaks must be a list of at most {MAX_BREAKS_PER_SHIFT} breaks.")
        return []
    length = (_after(end, start) or DAY_SECONDS) if None not in (start, end) else 0
    cleaned, spans = [], []
    for index, item in enumerate(raw, start=1):
        label = f"{shift_label}, break {index}"
        if not isinstance(item, dict):
            errors.append(f"{label}: must be an object.")
            continue
        name = _text(item, "name", label, errors)
        b_start = _clock(item, "start_time", label, errors)
        b_end = _clock(item, "end_time", label, errors)
        enabled = _flag(item, label, errors)
        if None in (b_start, b_end, start, end):
            continue
        offset_start, offset_end = _after(b_start, start), _after(b_end, start) or DAY_SECONDS
        if b_start == b_end or not offset_start < offset_end <= length:
            errors.append(f"{label}: must fall entirely inside its shift ({start:%H:%M}-{end:%H:%M}).")
            continue
        if enabled:
            spans.append((offset_start, offset_end, index))
        cleaned.append({"name": name, "start_time": b_start, "end_time": b_end, "is_enabled": enabled})
    if _overlaps(spans):
        errors.append(f"{shift_label}: enabled breaks must not overlap.")
    return cleaned


def parse_shifts(raw):
    """Validate a list of shift payloads.

    Parameters
    ----------
    raw : list of dict
        Shifts with ``name``, ``start_time``, ``end_time`` (``HH:MM``), ``working_days``
        (ISO weekdays, Monday = 1), optional ``is_enabled`` and optional ``breaks``
        (each with ``name``, ``start_time``, ``end_time`` and optional ``is_enabled``).

    Returns
    -------
    list of dict
        Cleaned shifts ready for :func:`replace_shifts`.

    Raises
    ------
    ScheduleError
        With every problem found: bad fields, breaks outside their shift, overlapping
        enabled breaks or overlapping enabled shifts.
    """
    if not isinstance(raw, list) or len(raw) > MAX_SHIFTS:
        raise ScheduleError([f"shifts must be a list of at most {MAX_SHIFTS} shifts."])
    errors, cleaned, week = [], [], []
    for index, item in enumerate(raw, start=1):
        label = f"Shift {index}"
        if not isinstance(item, dict):
            errors.append(f"{label}: must be an object.")
            continue
        name = _text(item, "name", label, errors)
        label = f"Shift {index} ({name})" if name else label
        start = _clock(item, "start_time", label, errors)
        end = _clock(item, "end_time", label, errors)
        days = item.get("working_days")
        if (
            not isinstance(days, list) or not days
            or any(isinstance(day, bool) or day not in WEEKDAYS for day in days)
        ):
            errors.append(f"{label}: working_days must list weekdays 1 (Monday) to 7 (Sunday).")
            days = None
        enabled = _flag(item, label, errors)
        breaks = _breaks(item.get("breaks"), label, start, end, errors)
        if name is None or start is None or end is None or days is None:
            continue
        if enabled:
            length = _after(end, start) or DAY_SECONDS
            for day in set(days):
                begin = (day - 1) * DAY_SECONDS + _seconds(start)
                week.append((begin, min(begin + length, WEEK_SECONDS), index))
                if begin + length > WEEK_SECONDS:  # Sunday night continues into Monday
                    week.append((0, begin + length - WEEK_SECONDS, index))
        cleaned.append({
            "name": name, "start_time": start, "end_time": end,
            "working_days": days_to_mask(days), "is_enabled": enabled, "breaks": breaks,
        })
    if _overlaps(week):
        errors.append("Enabled shifts must not overlap on any working day.")
    if errors:
        raise ScheduleError(errors)
    return cleaned


def replace_shifts(owner, shifts):
    """Replace every shift (and break) of a line or station with ``shifts``; call inside a transaction."""
    field = "station" if owner._meta.model_name == "station" else "production_line"
    ProductionShift.objects.filter(**{field: owner}).delete()  # breaks cascade
    for item in shifts:
        values = {key: value for key, value in item.items() if key != "breaks"}
        record = ProductionShift.objects.create(**{field: owner}, **values)
        ShiftBreak.objects.bulk_create(ShiftBreak(shift=record, **value) for value in item["breaks"])


def shift_payload(record):
    """Serialize a stored shift with its breaks."""
    return {
        "id": record.pk, "name": record.name,
        "start_time": f"{record.start_time:%H:%M}", "end_time": f"{record.end_time:%H:%M}",
        "working_days": mask_to_days(record.working_days), "is_enabled": record.is_enabled,
        "breaks": [
            {
                "id": item.pk, "name": item.name, "start_time": f"{item.start_time:%H:%M}",
                "end_time": f"{item.end_time:%H:%M}", "is_enabled": item.is_enabled,
            }
            for item in record.breaks.all()
        ],
    }


def effective_payload(config):
    """Serialize the configuration the backend uses for a station, with the source of each part."""
    threshold = config.threshold_seconds
    return {
        "cycle_time_seconds": float(config.cycle_time_seconds) if config.cycle_time_seconds is not None else None,
        "cycle_time_source": config.cycle_time_source,
        "idle_timeout_minutes": (
            float(config.idle_timeout_minutes) if config.idle_timeout_minutes is not None else None
        ),
        "idle_threshold_seconds": threshold,
        "repeat_notification_seconds": REPEAT_NOTIFICATION_SECONDS,
        "schedule_source": config.schedule_source,
        "shifts": [
            {
                "name": shift.name, "start_time": f"{shift.start:%H:%M}", "end_time": f"{shift.end:%H:%M}",
                "working_days": sorted(shift.days),
                "breaks": [
                    {"name": item.name, "start_time": f"{item.start:%H:%M}", "end_time": f"{item.end:%H:%M}"}
                    for item in shift.breaks
                ],
            }
            for shift in config.shifts
        ],
        "working_days": sorted({day for shift in config.shifts for day in shift.days}),
        "timezone": config.timezone.key,
        "monitoring_enabled": not config.issues,
        "issues": config.issues,
    }
