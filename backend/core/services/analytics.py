"""Production analytics over the central ProductionEvent ledger.

All aggregation runs in the database (COUNT/AVG with GROUP BY on indexed
columns); individual events are never loaded into memory for totals.
Dates are local calendar days in ``PRODUCTION_REPORTING_TIMEZONE`` and are
converted to half-open UTC ranges before filtering on ``occurred_at``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal, overload

from django.conf import settings
from django.db.models import Avg, Count, Max, Min, Prefetch, Q
from django.utils import timezone

from core.models import MachineStateInterval, Plant, PLCDevice, PLCLiveSnapshot, PLCTag, ProductionEvent, ProductionLine, Station
from core.services.time_buckets import (
    hour_starts_between,
    local_day_bounds,
    local_today,
    reporting_timezone,
)
from core.services.production_schedule import daily_production_ideal_time

PASS = ProductionEvent.Result.PASS
FAIL = ProductionEvent.Result.FAIL
CONNECTED = PLCDevice.ConnectionStatus.CONNECTED
STALE = "STALE"
MAX_LIVE_PLCS = 200
IPV4_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


class AnalyticsRequestError(ValueError):
    """Invalid filter parameters; maps to HTTP 400."""


class ScopeNotFound(LookupError):
    """A referenced plant, line or station does not exist; maps to HTTP 404."""


@dataclass(frozen=True)
class Scope:
    plant: Plant | None = None
    line: ProductionLine | None = None
    station: Station | None = None

    @property
    def level(self) -> str:
        if self.station:
            return "station"
        if self.line:
            return "line"
        if self.plant:
            return "plant"
        return "all"

    def event_filter(self) -> Q:
        if self.station:
            return Q(station=self.station)
        if self.line:
            return Q(production_line=self.line)
        if self.plant:
            return Q(plant=self.plant)
        return Q()

    def station_filter(self, prefix: str = "") -> Q:
        if self.station:
            return Q(**{f"{prefix}pk": self.station.pk})
        if self.line:
            return Q(**{f"{prefix}production_line": self.line})
        if self.plant:
            return Q(**{f"{prefix}production_line__plant": self.plant})
        return Q()

    def describe(self) -> dict:
        return {
            "level": self.level,
            "plant": _ref(self.plant, "plant_id"),
            "line": _ref(self.line, "line_id"),
            "station": _ref(self.station, "station_id"),
        }


@dataclass(frozen=True)
class Period:
    date_from: date
    date_to: date
    start: datetime
    end: datetime

    def describe(self) -> dict:
        return {
            "date_from": self.date_from.isoformat(), "date_to": self.date_to.isoformat(),
            "start": self.start.isoformat(), "end": self.end.isoformat(),
            "timezone": settings.PRODUCTION_REPORTING_TIMEZONE,
            "is_today": self.date_from == self.date_to == local_today(),
        }


def _ref(obj, code_field):
    if obj is None:
        return None
    return {"id": obj.pk, "code": getattr(obj, code_field), "name": obj.name}


def _optional_int(params, name):
    raw = params.get(name)
    if raw in (None, "", "null", "all"):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise AnalyticsRequestError(f"{name} must be an integer id.") from exc
    if value <= 0:
        raise AnalyticsRequestError(f"{name} must be a positive integer id.")
    return value


def resolve_scope(params) -> Scope:
    plant_pk = _optional_int(params, "plant_id")
    line_pk = _optional_int(params, "line_id")
    station_pk = _optional_int(params, "station_id")
    plant = line = station = None
    if station_pk is not None:
        station = Station.objects.select_related("production_line__plant").filter(pk=station_pk).first()
        if station is None:
            raise ScopeNotFound("Station not found.")
        line, plant = station.production_line, station.production_line.plant
        if line_pk is not None and line_pk != line.pk:
            raise AnalyticsRequestError("station_id does not belong to line_id.")
        if plant_pk is not None and plant_pk != plant.pk:
            raise AnalyticsRequestError("station_id does not belong to plant_id.")
    elif line_pk is not None:
        line = ProductionLine.objects.select_related("plant").filter(pk=line_pk).first()
        if line is None:
            raise ScopeNotFound("Production line not found.")
        plant = line.plant
        if plant_pk is not None and plant_pk != plant.pk:
            raise AnalyticsRequestError("line_id does not belong to plant_id.")
    elif plant_pk is not None:
        plant = Plant.objects.filter(pk=plant_pk).first()
        if plant is None:
            raise ScopeNotFound("Plant not found.")
    return Scope(plant=plant, line=line, station=station)


def _parse_date(params, name):
    raw = params.get(name)
    if raw in (None, ""):
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise AnalyticsRequestError(f"{name} must be a date in YYYY-MM-DD format.") from exc


@overload
def resolve_period(params, require_dates: Literal[True]) -> Period: ...
@overload
def resolve_period(params, require_dates: bool = False) -> Period | None: ...
def resolve_period(params, require_dates: bool = False) -> Period | None:
    date_from = _parse_date(params, "date_from")
    date_to = _parse_date(params, "date_to")
    # A single given date is used for both ends of the range.
    date_from = date_from or date_to
    date_to = date_to or date_from
    if date_from is None or date_to is None:
        if not require_dates:
            return None
        date_from = date_to = local_today()
    if date_from > date_to:
        raise AnalyticsRequestError("date_from must be on or before date_to.")
    span = (date_to - date_from).days + 1
    if span > settings.DASHBOARD_MAX_RANGE_DAYS:
        raise AnalyticsRequestError(
            f"The date range may cover at most {settings.DASHBOARD_MAX_RANGE_DAYS} days."
        )
    start, end = local_day_bounds(date_from, date_to)
    return Period(date_from=date_from, date_to=date_to, start=start, end=end)


def _events(scope: Scope, period: Period | None):
    queryset = ProductionEvent.objects.filter(scope.event_filter())
    if period is not None:
        queryset = queryset.filter(occurred_at__gte=period.start, occurred_at__lt=period.end)
    return queryset


PRODUCTION_AGGREGATES = {
    "total": Count("id"),
    "passed": Count("id", filter=Q(result=PASS)),
    "failed": Count("id", filter=Q(result=FAIL)),
    "avg_cycle_time": Avg("cycle_time_seconds"),
    "cycle_time_samples": Count("cycle_time_seconds"),
}


def _empty_hourly_oee(reason: str | None) -> dict:
    return {
        "availability_percent": None, "performance_percent": None, "quality_percent": None,
        "oee_percent": None, "scheduled_seconds": None, "maintenance_excluded_seconds": None,
        "idle_seconds": None, "operating_seconds": None, "ideal_output_seconds": None,
        "total": 0, "pass": 0, "station_count": 0, "reason": reason,
        "_scheduled": 0.0, "_operating": 0.0, "_ideal_output": 0.0,
        "_pass": 0, "_total": 0, "_invalid": False, "_scheduled_raw": 0.0,
        "_maintenance": 0.0, "_idle": 0.0, "_station_count": 0,
        "_plc_count": 0, "_resource_invalid": False,
    }


def _plc_state_coverage(station: Station, config, start: datetime, end: datetime, exclusions=()) -> dict:
    """Measure RUNNING/IDLE coverage per active PLC within eligible shift intervals."""
    from core.models import MachineStateInterval, PLCTag
    from core.services.machine_state import IDLE, RUNNING
    from core.services.production_schedule import eligible_intervals

    plc_ids = list(PLCDevice.objects.filter(station=station, is_active=True).values_list("pk", flat=True))
    if not plc_ids:
        return {"plc_count": 0, "scheduled": 0.0, "operating": 0.0, "idle": 0.0, "complete": False,
                "reason": "No active PLCs are configured for this station."}
    tagged_ids = set(PLCTag.objects.filter(
        plc_id__in=plc_ids, is_active=True, role=PLCTag.TagRole.MACHINE_STATE,
    ).values_list("plc_id", flat=True))
    if tagged_ids != set(plc_ids):
        return {"plc_count": len(plc_ids), "scheduled": 0.0, "operating": 0.0, "idle": 0.0, "complete": False,
                "reason": "Machine-state tags must be configured for every active PLC."}

    eligible = list(eligible_intervals(config.shifts, config.timezone, start, end, exclusions=exclusions))
    expected = sum((right - left).total_seconds() for left, right in eligible)
    running_seconds = idle_seconds = 0.0
    for plc_id in plc_ids:
        rows = MachineStateInterval.objects.filter(
            plc_id=plc_id, started_at__lt=end, last_observed_at__gt=start,
        ).order_by("started_at", "id").values_list("state", "started_at", "last_observed_at")
        machine_running = machine_idle = 0.0
        for state, observed_start, observed_end in rows:
            if state not in (RUNNING, IDLE):
                continue
            for eligible_start, eligible_end in eligible:
                left = max(start, observed_start, eligible_start)
                right = min(end, observed_end, eligible_end)
                seconds = max(0.0, (right - left).total_seconds())
                if state == RUNNING:
                    machine_running += seconds
                elif state == IDLE:
                    machine_idle += seconds
        running_seconds += machine_running
        idle_seconds += machine_idle

    # Every PLC must have a RUNNING or IDLE observation covering its entire
    # scheduled, break-excluded, maintenance-excluded period. UNKNOWN and
    # missing time invalidate OEE instead of being inferred.
    tolerance = max(1.0, station.polling_interval_ms / 1000.0 * 2)
    complete = expected > 0 and all(
        abs((running_seconds + idle_seconds) / len(plc_ids) - expected) <= tolerance
        for _ in [0]
    )
    return {
        "plc_count": len(plc_ids), "scheduled": expected * len(plc_ids),
        "operating": running_seconds, "idle": idle_seconds, "complete": complete,
        "reason": None if complete else "PLC machine-state history contains UNKNOWN or unobserved time; OEE is incomplete.",
    }

def _hourly_idle_by_station(scope: Scope, period: Period, now: datetime | None = None) -> dict:
    """Infer station idle only between consecutive results across all its PLCs.

    A station is productive when any attached PLC records a result. Summing
    independent PLC gaps double-counts overlapping time and can exceed the
    station's scheduled time, so intervals are evaluated at station level.
    """
    from core.services.time_buckets import reporting_timezone

    threshold = float(getattr(settings, "PRODUCTION_IDLE_THRESHOLD_SECONDS", 60))
    tz = reporting_timezone()
    previous_by_station = {}
    idle_by_station_hour = {}
    events = (
        ProductionEvent.objects.filter(
            scope.event_filter(),
            occurred_at__gte=period.start - timedelta(seconds=threshold),
            occurred_at__lt=min(period.end, now) if now is not None else period.end,
        )
        .order_by("station_id", "occurred_at", "id")
        .values_list("station_id", "occurred_at")
    )
    for station_id, occurred_at in events.iterator(chunk_size=1000):
        previous = previous_by_station.get(station_id)
        if previous is not None and previous.astimezone(tz).date() != occurred_at.astimezone(tz).date():
            previous = None
        if previous is not None:
            gap = (occurred_at - previous).total_seconds()
            if gap > threshold:
                cursor = max(previous + timedelta(seconds=threshold), period.start)
                stop = min(occurred_at, period.end, now) if now is not None else min(occurred_at, period.end)
                while cursor < stop:
                    local = cursor.astimezone(tz)
                    hour_start = local.replace(minute=0, second=0, microsecond=0).astimezone(UTC)
                    hour_end = min(hour_start + timedelta(hours=1), stop)
                    seconds = max(0.0, (hour_end - cursor).total_seconds())
                    if seconds:
                        key_hour = (station_id, hour_start)
                        idle_by_station_hour[key_hour] = idle_by_station_hour.get(key_hour, 0.0) + seconds
                    cursor = hour_end
        previous_by_station[station_id] = occurred_at

    # The final result has no following event to close its idle interval.
    # For the live bucket (and elapsed hours after the last result), count
    # the elapsed tail after the same grace threshold up to now.
    if now is not None:
        stop = min(period.end, now)
        for station_id, previous in previous_by_station.items():
            cursor = max(previous + timedelta(seconds=threshold), period.start)
            while cursor < stop:
                local = cursor.astimezone(tz)
                hour_start = local.replace(minute=0, second=0, microsecond=0).astimezone(UTC)
                hour_end = min(hour_start + timedelta(hours=1), stop)
                seconds = max(0.0, (hour_end - cursor).total_seconds())
                if seconds:
                    key_hour = (station_id, hour_start)
                    idle_by_station_hour[key_hour] = idle_by_station_hour.get(key_hour, 0.0) + seconds
                cursor = hour_end
    return idle_by_station_hour

def _hourly_station_oee(scope: Scope, period: Period, buckets: list[dict], now: datetime) -> None:
    """Attach schedule-aware hourly OEE from elapsed scheduled time and production."""
    from core.services.production_schedule import (
        active_seconds, maintenance_windows, resolve_config, schedule_prefetch,
    )

    event_station_ids = _events(scope, period).values("station_id")
    stations = list(
        Station.objects.filter(scope.station_filter())
        .filter(
            Q(is_active=True, production_line__is_active=True, production_line__plant__is_active=True)
            | Q(pk__in=event_station_ids)
        )
        .select_related("production_line__plant")
        .prefetch_related(*schedule_prefetch())
        .order_by("pk")
    )
    # OEE for the live bucket must include only results that have actually
    # arrived by the evaluation instant. Historical buckets remain complete.
    event_rows = (
        _events(scope, period).filter(occurred_at__lte=now).exclude(hour_bucket_start__isnull=True)
        .values("station_id", "hour_bucket_start")
        .annotate(**PRODUCTION_AGGREGATES)
    )
    production = {
        (row["station_id"], row["hour_bucket_start"]): row
        for row in event_rows
    }
    by_start = {
        datetime.fromisoformat(bucket["hour_start"]).astimezone(UTC): bucket
        for bucket in buckets
    }
    for bucket in buckets:
        bucket["oee"] = _empty_hourly_oee(
            "Hour is in the future." if bucket["is_future"] else None
        )

    for station in stations:
        raw_ideal = station.effective_ideal_cycle_time_seconds
        ideal = float(raw_ideal) if raw_ideal is not None else None
        config = resolve_config(station)
        maintenance = maintenance_windows(station, open_end=now)
        for hour_start, bucket in by_start.items():
            hour_end = hour_start + timedelta(hours=1)
            measured_end = min(hour_end, now)
            # A future hour has no elapsed time. The current hour is measured
            # only through now; completed hours retain their full-hour bounds.
            if hour_start >= now:
                continue
            row = production.get((station.pk, hour_start), {})
            total = int(row.get("total") or 0)
            passed = int(row.get("passed") or 0)
            scheduled_per_plc = active_seconds(config.shifts, config.timezone, hour_start, measured_end)
            net_per_plc = active_seconds(
                config.shifts, config.timezone, hour_start, measured_end, exclusions=maintenance,
            )
            plc_count = PLCDevice.objects.filter(station=station, is_active=True).count()
            state_tag_count = PLCTag.objects.filter(
                plc__station=station, plc__is_active=True, is_active=True,
                role=PLCTag.TagRole.MACHINE_STATE,
            ).values("plc_id").distinct().count()
            resource = _plc_state_coverage(station, hour_start, measured_end)
            scheduled = scheduled_per_plc * plc_count
            net_scheduled = net_per_plc * plc_count
            maintenance_excluded = max(0.0, scheduled - net_scheduled)
            idle_seconds = resource["idle"]
            operating = resource["operating"]
            availability = operating / net_scheduled * 100 if net_scheduled > 0 else None
            performance = ideal * total / operating * 100 if ideal is not None and operating > 0 else None
            quality = passed / total * 100 if total > 0 else None
            oee = availability * performance * quality / 10000 if all(
                x is not None for x in (availability, performance, quality)
            ) else None
            part = bucket["oee"]
            part["_scheduled"] += max(0.0, net_scheduled)
            part["_operating"] += operating
            part["_ideal_output"] += (ideal or 0.0) * total
            part["_pass"] += passed
            part["_total"] += total
            # Invalid historical stations invalidate the aggregate. For the
            # current hour, absent production is normal until the first result.
            part["_invalid"] = part["_invalid"] or (
                (not bucket["is_current"] or total > 0)
                and (ideal is None or not config.shifts or net_scheduled <= 0 or oee is None or not resource["complete"])
            )
            part["_station_count"] += 1
            part["_plc_count"] += plc_count
            part["_resource_invalid"] = part["_resource_invalid"] or state_tag_count != plc_count or not resource["complete"]
            part["_scheduled_raw"] += scheduled
            part["_maintenance"] += maintenance_excluded
            part["_idle"] += idle_seconds

    for bucket in buckets:
        part = bucket["oee"]
        if bucket["is_future"]:
            bucket["oee"] = {
                "availability_percent": None,
                "performance_percent": None,
                "quality_percent": None,
                "oee_percent": None,
                "scheduled_seconds": 0.0,
                "maintenance_excluded_seconds": 0.0,
                "idle_seconds": 0.0,
                "operating_seconds": None,
                "ideal_output_seconds": None,
                "total": 0,
                "pass": 0,
                "station_count": part["_station_count"],
                "reason": "Hour is in the future.",
            }
            continue
        scheduled = part["_scheduled"]
        operating = part["_operating"]
        total = part["_total"]
        passed = part["_pass"]
        ideal_output = part["_ideal_output"]
        availability = operating / scheduled * 100 if scheduled > 0 else None
        performance = ideal_output / operating * 100 if operating > 0 else None
        quality = passed / total * 100 if total > 0 else None
        value = availability * performance * quality / 10000 if all(
            x is not None for x in (availability, performance, quality)
        ) else None
        if part["_invalid"] or part["_resource_invalid"]:
            availability = performance = quality = value = None
        reason = (
            "Required OEE inputs are incomplete for one or more stations." if part["_invalid"]
            else "PLC machine-state history is incomplete for one or more active PLCs." if part["_resource_invalid"]
            else "No scheduled operating time has elapsed in this hour." if scheduled <= 0
            else "No completed production events in this hour." if total <= 0
            else "No operating time remains after scheduled idle deduction." if operating <= 0
            else None
        )
        bucket["oee"] = {
            "availability_percent": round(availability, 3) if availability is not None else None,
            "performance_percent": round(performance, 3) if performance is not None else None,
            "quality_percent": round(quality, 3) if quality is not None else None,
            "oee_percent": round(value, 3) if value is not None else None,
            "scheduled_seconds": round(scheduled, 3),
            "maintenance_excluded_seconds": round(part["_maintenance"], 3),
            "idle_seconds": round(part["_idle"], 3),
            "operating_seconds": round(operating, 3) if not part["_invalid"] else None,
            "ideal_output_seconds": round(ideal_output, 3),
            "total": total,
            "pass": passed,
            "station_count": part["_station_count"],
            "plc_count": part["_plc_count"],
            "reason": reason,
        }

def _cycle_time_metrics(scope: Scope, period: Period) -> dict:
    """Calculate cycle samples and excess idle gaps between completed products.

    Event intervals are compared only within the same PLC. Intervals up to the
    configured idle threshold may be used as fallback cycle-time samples;
    longer intervals are excluded from cycle time and counted as idle time
    beyond that threshold.
    """
    by_hour = {}
    by_station = {}
    all_values = []
    all_idle = []
    previous_by_plc = {}
    idle_threshold = float(getattr(settings, "PRODUCTION_IDLE_THRESHOLD_SECONDS", 60))
    reporting_tz = reporting_timezone()
    events = (
        ProductionEvent.objects.filter(
            scope.event_filter(),
            occurred_at__gte=period.start - timedelta(seconds=idle_threshold),
            occurred_at__lt=period.end,
        )
        .order_by("plc_id", "occurred_at", "id")
        .values_list("plc_id", "station_id", "occurred_at", "cycle_time_seconds", "hour_bucket_start")
    )
    for plc_id, station_id, occurred_at, measured_seconds, hour_start in events.iterator(chunk_size=1000):
        plc_key = (station_id, plc_id)
        previous = previous_by_plc.get(plc_key)
        # Production-day boundaries reset interval inference. An event just
        # before midnight must not make the first event of the next shift/day
        # look like one enormous idle gap or cycle-time sample.
        if (
            previous is not None
            and previous.astimezone(reporting_tz).date()
            != occurred_at.astimezone(reporting_tz).date()
        ):
            previous = None
        sample = None
        idle_seconds = 0.0
        interval = (occurred_at - previous).total_seconds() if previous is not None else None
        if interval is not None and interval > idle_threshold:
            idle_seconds = interval - idle_threshold
        if measured_seconds is not None and float(measured_seconds) > 0:
            sample = float(measured_seconds)
        elif interval is not None and 0 < interval <= idle_threshold:
            sample = interval

        if occurred_at >= period.start and hour_start is not None:
            if sample is not None:
                all_values.append(sample)
                by_station.setdefault(station_id, {"cycles": [], "idle": []})["cycles"].append(sample)
                by_hour.setdefault(hour_start, {"cycles": [], "idle": []})["cycles"].append(sample)
            if idle_seconds > 0:
                all_idle.append(idle_seconds)
                by_station.setdefault(station_id, {"cycles": [], "idle": []})["idle"].append(idle_seconds)
                by_hour.setdefault(hour_start, {"cycles": [], "idle": []})["idle"].append(idle_seconds)
        previous_by_plc[plc_key] = occurred_at

    def aggregate(values, idle_values=None):
        idle_values = idle_values or []
        return {
            "avg_cycle_time": sum(values) / len(values) if values else None,
            "cycle_time_samples": len(values),
            "min_cycle_time": min(values) if values else None,
            "max_cycle_time": max(values) if values else None,
            "idle_time_seconds": round(sum(idle_values), 3),
            "idle_gap_count": len(idle_values),
            "max_idle_time_seconds": round(max(idle_values), 3) if idle_values else 0.0,
        }

    return {
        "all": aggregate(all_values, all_idle),
        "by_station": {
            key: aggregate(value["cycles"], value["idle"])
            for key, value in by_station.items()
        },
        "by_hour": {
            key: aggregate(value["cycles"], value["idle"])
            for key, value in by_hour.items()
        },
    }


def _round(value, digits=3):
    if value is None:
        return None
    return round(float(value), digits)


def _production(row: dict | None) -> dict:
    row = row or {}
    total = row.get("total") or 0
    passed = row.get("passed") or 0
    return {
        "total": total,
        "pass": passed,
        "fail": row.get("failed") or 0,
        "pass_rate": round(passed * 100 / total, 2) if total else None,
        "avg_cycle_time_seconds": _round(row.get("avg_cycle_time")),
        "cycle_time_samples": row.get("cycle_time_samples") or 0,
    }



def _normalise_tag_config_snapshot(snapshot):
    """Validate event-time tag metadata and the station-level measurement map."""
    if not isinstance(snapshot, dict):
        return {}, None
    metadata = snapshot.get("_meta")
    measurement_mapping = (
        metadata.get("measurement_result_mapping")
        if isinstance(metadata, dict)
        else None
    )
    if not isinstance(measurement_mapping, dict):
        measurement_mapping = None

    normalised = {}
    for name, config in snapshot.items():
        if name == "_meta" or not isinstance(name, str) or not name:
            continue
        if not isinstance(config, dict):
            continue
        role = config.get("role")
        if role not in {PLCTag.TagRole.RESULT, PLCTag.TagRole.MEASUREMENT}:
            continue
        mapping = config.get("state_mapping")
        normalised[name] = {
            "role": role,
            "include": config.get("include") is True,
            "state_mapping": mapping if isinstance(mapping, dict) else {},
        }
    return normalised, measurement_mapping


def _failure_reasons(tag_values, tag_config_snapshot):
    """Return included measurement failures when the master result is FAIL."""
    values = tag_values if isinstance(tag_values, dict) else {}
    configured, station_measurement_mapping = _normalise_tag_config_snapshot(
        tag_config_snapshot
    )
    result_tags = {
        name: config for name, config in configured.items()
        if config["role"] == PLCTag.TagRole.RESULT
    }
    if len(result_tags) != 1:
        return []
    result_name, result_config = next(iter(result_tags.items()))
    raw_result = values.get(result_name)
    if result_name not in values or isinstance(raw_result, bool):
        return []
    result_label = result_config["state_mapping"].get(str(raw_result))
    if not isinstance(result_label, str) or result_label.strip().casefold() != "fail":
        return []

    reasons = []
    for name, config in configured.items():
        if config["role"] != PLCTag.TagRole.MEASUREMENT or not config["include"]:
            continue
        raw_value = values.get(name)
        if name not in values or isinstance(raw_value, bool):
            continue
        mapping = (
            station_measurement_mapping
            if station_measurement_mapping is not None
            else config["state_mapping"]
        )
        label = mapping.get(str(raw_value))
        if isinstance(label, str) and label.strip().casefold() == "fail":
            reasons.append({"code": name, "name": name})
    return sorted(reasons, key=lambda item: item["code"])


def _failure_metadata(events):
    """Collect included measurement names from event snapshots."""
    names = set()
    for snapshot in events.filter(result=FAIL).values_list(
        "failure_tag_config_snapshot", flat=True
    ).iterator(chunk_size=500):
        configured, _ = _normalise_tag_config_snapshot(snapshot)
        names.update(
            name for name, config in configured.items()
            if config["role"] == PLCTag.TagRole.MEASUREMENT and config["include"]
        )
    return {name: 0 for name in names}




def failure_analysis(events) -> dict:
    """Aggregate measurement failures gated by their event's master result tag."""
    counts = _failure_metadata(events)
    failed_events = classified_events = multiple_reason_events = 0
    failed_test_occurrences = 0
    rows = events.filter(result=FAIL).values_list(
        "tag_values", "failure_tag_config_snapshot"
    ).iterator(chunk_size=500)
    for tag_values, snapshot in rows:
        failed_events += 1
        reasons = _failure_reasons(tag_values, snapshot)
        if reasons:
            classified_events += 1
        if len(reasons) > 1:
            multiple_reason_events += 1
        failed_test_occurrences += len(reasons)
        for reason in reasons:
            code = reason["code"]
            counts[code] = counts.get(code, 0) + 1
    return {
        "failed_events": failed_events,
        "failed_test_occurrences": failed_test_occurrences,
        "classified_failed_events": classified_events,
        "unclassified_failed_events": failed_events - classified_events,
        "multiple_reason_events": multiple_reason_events,
        "percentage_basis": "failed_test_occurrences",
        "reasons": [
            {
                "code": name,
                "name": name,
                "count": count,
                "percentage": round(count * 100 / failed_test_occurrences, 2)
                if failed_test_occurrences else 0.0,
            }
            for name, count in sorted(counts.items())
        ],
    }


def hourly_failure_reasons(events) -> dict:
    """Count configured measurement failures by reporting-hour bucket."""
    counts_by_hour = {}
    unclassified_by_hour = {}
    rows = events.filter(
        result=FAIL, hour_bucket_start__isnull=False
    ).values_list(
        "hour_bucket_start", "tag_values", "failure_tag_config_snapshot"
    ).iterator(chunk_size=500)
    for hour_start, tag_values, snapshot in rows:
        reasons = _failure_reasons(tag_values, snapshot)
        counts = counts_by_hour.setdefault(hour_start, {})
        for reason in reasons:
            name = reason["code"]
            counts[name] = counts.get(name, 0) + 1
        if not reasons:
            unclassified_by_hour[hour_start] = (
                unclassified_by_hour.get(hour_start, 0) + 1
            )

    hours = set(counts_by_hour) | set(unclassified_by_hour)
    return {
        hour: {
            "failure_reasons": [
                {"code": name, "name": name, "count": count}
                for name, count in sorted(counts_by_hour.get(hour, {}).items())
            ],
            "unclassified_failures": unclassified_by_hour.get(hour, 0),
        }
        for hour in hours
    }


def _ideal(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _capacity(ideal: Decimal | None) -> dict:
    """Theoretical station units/hour from its configured ideal cycle time."""
    if ideal is None or ideal <= 0:
        return {"per_hour": None}
    return {"per_hour": round(3600 / float(ideal), 2)}


def _stale_after_seconds(polling_interval_ms: int) -> float:
    return max(float(settings.LIVE_SNAPSHOT_STALE_SECONDS), 3 * polling_interval_ms / 1000)


def effective_status(snapshot: PLCLiveSnapshot | None, polling_interval_ms: int, now: datetime) -> str:
    if snapshot is None:
        return PLCDevice.ConnectionStatus.UNKNOWN
    if snapshot.connection_status == CONNECTED:
        last = snapshot.last_success_at
        if last is not None and (now - last).total_seconds() <= _stale_after_seconds(polling_interval_ms):
            return CONNECTED
        return STALE
    return snapshot.connection_status


def _active_plcs(scope: Scope):
    return (
        PLCDevice.objects.filter(
            scope.station_filter("station__"), is_active=True, station__is_active=True,
            station__production_line__is_active=True, station__production_line__plant__is_active=True,
        )
        .select_related("station", "live_snapshot")
        .order_by("station__name", "name", "id")
    )


def connectivity(scope: Scope, now: datetime | None = None) -> dict:
    now = now or timezone.now()
    counts = {"CONNECTED": 0, STALE: 0, "ERROR": 0, "DISCONNECTED": 0, "UNKNOWN": 0}
    total = 0
    for plc in _active_plcs(scope).iterator(chunk_size=500):
        snapshot = getattr(plc, "live_snapshot", None)
        status = effective_status(snapshot, plc.station.polling_interval_ms, now)
        counts[status] = counts.get(status, 0) + 1
        total += 1
    return {
        "active_plcs": total,
        "connected": counts["CONNECTED"],
        "disconnected": total - counts["CONNECTED"],
        "by_status": counts,
    }


def collector_status() -> dict:
    from collector.services.runtime import collector_runtime

    return {
        "enabled": settings.COLLECTION_ENABLED,
        "running_in_this_process": collector_runtime.is_running,
        "mode": settings.PLC_MODE,
    }


def _hierarchy_counts(scope: Scope) -> dict:
    stations = Station.objects.filter(
        scope.station_filter(), is_active=True, production_line__is_active=True,
        production_line__plant__is_active=True,
    )
    if scope.line:
        lines = ProductionLine.objects.filter(pk=scope.line.pk, is_active=True, plant__is_active=True)
    elif scope.plant:
        lines = ProductionLine.objects.filter(plant=scope.plant, is_active=True, plant__is_active=True)
    else:
        lines = ProductionLine.objects.filter(is_active=True, plant__is_active=True)
    plants = Plant.objects.filter(is_active=True)
    if scope.plant:
        plants = plants.filter(pk=scope.plant.pk)
    return {
        "plants": plants.count(),
        "lines": lines.count(),
        "stations": stations.count(),
        "plcs": PLCDevice.objects.filter(
            scope.station_filter("station__"), is_active=True, station__in=stations,
        ).count(),
    }


def _station_performance(scope: Scope, period: Period, cycle_metrics: dict | None = None) -> list[dict]:
    """Per-station production, cycle time and schedule inputs for OEE."""
    from datetime import timedelta
    from core.services.production_schedule import daily_production_ideal_time, resolve_config, schedule_prefetch

    rows = {
        row["station"]: row
        for row in _events(scope, period).values("station").annotate(**PRODUCTION_AGGREGATES)
    }
    stations = list(
        Station.objects.filter(scope.station_filter())
        .filter(Q(is_active=True, production_line__is_active=True, production_line__plant__is_active=True) | Q(pk__in=rows.keys()))
        .select_related("production_line__plant")
        .prefetch_related(*schedule_prefetch())
        .annotate(active_plc_count=Count("plcs", filter=Q(plcs__is_active=True)))
        .order_by("production_line__plant__name", "production_line__name", "name")
    )
    result = []
    day_count = (period.date_to - period.date_from).days + 1
    for station in stations:
        ideal = station.effective_ideal_cycle_time_seconds
        production = _production(rows.get(station.pk))
        if cycle_metrics is not None:
            production.update(cycle_metrics["by_station"].get(station.pk, {
                "avg_cycle_time": None, "cycle_time_samples": 0,
                "min_cycle_time": None, "max_cycle_time": None,
                "idle_time_seconds": 0.0, "idle_gap_count": 0,
                "max_idle_time_seconds": 0.0,
            }))
            production["avg_cycle_time_seconds"] = _round(production.pop("avg_cycle_time"))

        scheduled_seconds = 0.0
        maintenance_excluded_seconds = 0.0
        operating_seconds = idle_seconds = 0.0
        schedule_configured = True
        resource_complete = True
        resource_reason = None
        config = resolve_config(station)
        active_plc_ids = list(PLCDevice.objects.filter(
            station=station, is_active=True,
        ).values_list("pk", flat=True))
        tagged_plc_ids = set(PLCTag.objects.filter(
            plc_id__in=active_plc_ids, is_active=True, role=PLCTag.TagRole.MACHINE_STATE,
        ).values_list("plc_id", flat=True))
        resource_complete = bool(active_plc_ids) and tagged_plc_ids == set(active_plc_ids)
        if not active_plc_ids:
            resource_reason = "No active PLCs are configured for this station."
        elif not resource_complete:
            resource_reason = "Machine-state tags must be configured for every active PLC."
        current_day = period.date_from
        while current_day <= period.date_to:
            daily = daily_production_ideal_time(station, current_day)
            if daily["scheduled_seconds"] is None or daily["ideal_seconds"] is None:
                schedule_configured = False
                break
            scheduled_seconds += daily["scheduled_seconds"] * len(active_plc_ids)
            maintenance_excluded_seconds += (daily["maintenance_excluded_seconds"] or 0.0) * len(active_plc_ids)
            current_day += timedelta(days=1)

        # Use each PLC's own state history. Unobserved intervals are not treated as running.
        if resource_complete:
            observed_until = min(period.end, timezone.now())
            from core.services.machine_state import IDLE, RUNNING, _stale_after_seconds
            for plc_id in active_plc_ids:
                state_rows = MachineStateInterval.objects.filter(
                    plc_id=plc_id, state__in=[RUNNING, IDLE],
                    last_observed_at__gt=period.start, started_at__lt=observed_until,
                ).values_list("state", "started_at", "last_observed_at")
                observed_seconds = 0.0
                for state, interval_start, last_observed in state_rows:
                    left, right = max(period.start, interval_start), min(observed_until, last_observed)
                    seconds = max(0.0, (right - left).total_seconds())
                    observed_seconds += seconds
                    if state == RUNNING:
                        operating_seconds += seconds
                    else:
                        idle_seconds += seconds
                expected_seconds = max(0.0, (observed_until - period.start).total_seconds())
                if abs(observed_seconds - expected_seconds) > max(1.0, _stale_after_seconds(station.polling_interval_ms)):
                    resource_complete = False
                    resource_reason = "PLC machine-state history contains unobserved time; OEE is incomplete."
                    break


        net_scheduled_seconds = max(0.0, scheduled_seconds - maintenance_excluded_seconds)
        ideal_seconds = float(ideal) if ideal is not None else None
        total_cycles = int(production.get("total") or 0)
        pass_cycles = int(production.get("pass") or 0)
        availability = (
            operating_seconds / net_scheduled_seconds * 100
            if schedule_configured and resource_complete and net_scheduled_seconds > 0 else None
        )
        performance = (
            ideal_seconds * total_cycles / operating_seconds * 100
            if ideal_seconds is not None and resource_complete and operating_seconds > 0 else None
        )
        quality = pass_cycles / total_cycles * 100 if total_cycles > 0 else None
        oee = (
            availability * performance * quality / 10000
            if availability is not None and performance is not None and quality is not None else None
        )
        result.append({
            "id": station.pk, "code": station.station_id, "name": station.name,
            "line": {"id": station.production_line.pk, "name": station.production_line.name},
            "plant": {"id": station.production_line.plant.pk, "name": station.production_line.plant.name},
            "is_active": station.is_active,
            "active_plcs": station.active_plc_count,
            **production,
            "ideal_cycle_time_seconds": _ideal(ideal),
            "capacity": _capacity(ideal),
            "oee": {
                "availability_percent": round(availability, 3) if availability is not None else None,
                "performance_percent": round(performance, 3) if performance is not None else None,
                "quality_percent": round(quality, 3) if quality is not None else None,
                "oee_percent": round(oee, 3) if oee is not None else None,
                "scheduled_seconds": round(scheduled_seconds, 3) if schedule_configured else None,
                "maintenance_excluded_seconds": round(maintenance_excluded_seconds, 3) if schedule_configured else None,
                "idle_seconds": round(idle_seconds, 3),
                "operating_seconds": round(operating_seconds, 3) if schedule_configured and resource_complete else None,
                "ideal_cycle_time_seconds": _ideal(ideal),
                "reason": (
                    "Ideal cycle time is not configured." if ideal_seconds is None
                    else "No enabled production shift is configured for the selected period." if not schedule_configured
                    else resource_reason if not resource_complete
                    else "No scheduled operating time is available in the selected period." if net_scheduled_seconds <= 0
                    else "No operating time is available after idle-time deduction." if operating_seconds <= 0
                    else None
                ),
            },
        })
    return result

def _breakdown(scope: Scope, period: Period) -> dict:
    """Production of the next hierarchy level below the scope."""
    events = _events(scope, period)
    # Same precedence as Scope.level: station, line, plant, all.
    if scope.station is not None:
        level, key, items = "plc", "plc", list(scope.station.plcs.all().order_by("name"))
        code = "plc_id"
    elif scope.line is not None:
        level, key, items = "station", "station", list(scope.line.stations.all().order_by("name"))
        code = "station_id"
    elif scope.plant is not None:
        level, key, items = "line", "production_line", list(scope.plant.lines.all().order_by("name"))
        code = "line_id"
    else:
        level, key, items = "plant", "plant", list(Plant.objects.all().order_by("name"))
        code = "plant_id"
    rows = {row[key]: row for row in events.values(key).annotate(**PRODUCTION_AGGREGATES)}
    entries = []
    for item in items:
        if not item.is_active and item.pk not in rows:
            continue
        entries.append({
            "id": item.pk, "code": getattr(item, code), "name": item.name,
            "is_active": item.is_active, **_production(rows.get(item.pk)),
        })
    return {"level": level, "items": entries}


def summary(scope: Scope, period: Period) -> dict:
    totals = _events(scope, period).aggregate(
        **PRODUCTION_AGGREGATES,
        min_cycle_time=Min("cycle_time_seconds"), max_cycle_time=Max("cycle_time_seconds"),
    )
    cycle_metrics = _cycle_time_metrics(scope, period)
    production = _production(totals)
    production.update(cycle_metrics["all"])
    production["avg_cycle_time_seconds"] = _round(production.pop("avg_cycle_time"))
    production["min_cycle_time_seconds"] = _round(production.pop("min_cycle_time"))
    production["max_cycle_time_seconds"] = _round(production.pop("max_cycle_time"))
    production["idle_threshold_seconds"] = float(getattr(settings, "PRODUCTION_IDLE_THRESHOLD_SECONDS", 60))
    stations = _station_performance(scope, period, cycle_metrics)
    ideal_block = {
        "ideal_cycle_time_seconds": None,
        "configured": None,
        "capacity": None,
        "stations_missing_ideal": sum(
            1 for item in stations if item["is_active"] and item["ideal_cycle_time_seconds"] is None
        ),
        "daily_production_ideal_time_seconds": None,
        "daily_scheduled_time_seconds": None,
        "maintenance_excluded_seconds": None,
        "daily_ideal_time_date": None,
    }
    if scope.station:
        station_row = next((item for item in stations if item["id"] == scope.station.pk), None)
        ideal = scope.station.effective_ideal_cycle_time_seconds
        ideal_block.update({
            "ideal_cycle_time_seconds": _ideal(ideal),
            "configured": ideal is not None,
            "capacity": station_row["capacity"] if station_row else _capacity(ideal),
        })
        if period.date_from == period.date_to:
            daily = daily_production_ideal_time(scope.station, period.date_from)
            ideal_block.update({
                "daily_production_ideal_time_seconds": daily["ideal_seconds"],
                "daily_scheduled_time_seconds": daily["scheduled_seconds"],
                "maintenance_excluded_seconds": daily["maintenance_excluded_seconds"],
                "daily_ideal_time_date": period.date_from.isoformat(),
            })
    return {
        "scope": scope.describe(),
        "period": period.describe(),
        "hierarchy": _hierarchy_counts(scope),
        "production": production,
        "failure_analysis": failure_analysis(_events(scope, period)),
        "ideal": ideal_block,
        "connectivity": connectivity(scope),
        "collector": collector_status(),
        "breakdown": _breakdown(scope, period),
        "stations": stations,
        "generated_at": timezone.now().isoformat(),
    }


def hourly(scope: Scope, period: Period) -> dict:
    rows = {
        row["hour_bucket_start"]: row
        for row in _events(scope, period).exclude(hour_bucket_start__isnull=True)
        .values("hour_bucket_start").annotate(**PRODUCTION_AGGREGATES).order_by("hour_bucket_start")
    }
    reason_rows = hourly_failure_reasons(_events(scope, period))
    cycle_metrics = _cycle_time_metrics(scope, period)["by_hour"]
    tz = reporting_timezone()
    now = timezone.now()
    buckets = []
    for start in hour_starts_between(period.start, period.end):
        end = start + timedelta(hours=1)
        local_start, local_end = start.astimezone(tz), end.astimezone(tz)
        buckets.append({
            "hour_start": local_start.isoformat(),
            "hour_end": local_end.isoformat(),
            "date": local_start.date().isoformat(),
            "label": f"{local_start:%H:%M}–{local_end:%H:%M}",
            "is_current": start <= now < end,
            "is_future": start > now,
            **_production(rows.get(start)),
            "avg_cycle_time_seconds": _round(cycle_metrics.get(start, {}).get("avg_cycle_time")),
            "cycle_time_samples": cycle_metrics.get(start, {}).get("cycle_time_samples", 0),
            "idle_time_seconds": cycle_metrics.get(start, {}).get("idle_time_seconds", 0.0),
            "idle_gap_count": cycle_metrics.get(start, {}).get("idle_gap_count", 0),
            "max_idle_time_seconds": cycle_metrics.get(start, {}).get("max_idle_time_seconds", 0.0),
            **reason_rows.get(start, {"failure_reasons": [], "unclassified_failures": 0}),
        })
    _hourly_station_oee(scope, period, buckets, now)
    ideal = scope.station.effective_ideal_cycle_time_seconds if scope.station else None
    target_stations = Station.objects.filter(
        scope.station_filter(), is_active=True,
        production_line__is_active=True, production_line__plant__is_active=True,
    ).select_related("production_line")
    target_units_per_hour = sum(
        3600 / float(cycle_time)
        for cycle_time in (station.effective_ideal_cycle_time_seconds for station in target_stations)
        if cycle_time is not None and cycle_time > 0
    )
    return {
        "scope": scope.describe(),
        "period": period.describe(),
        "ideal_cycle_time_seconds": _ideal(ideal),
        "target_units_per_hour": round(target_units_per_hour, 2) if target_units_per_hour > 0 else None,
        "mixed_stations": scope.station is None,
        "buckets": buckets,
        "generated_at": now.isoformat(),
    }


def recent_events(scope: Scope, period: Period | None, limit: int, include_tag_values: bool) -> dict:
    events = (
        _events(scope, period)
        .select_related("plc", "station__production_line__plant")
        .order_by("-occurred_at", "-id")[:limit]
    )
    items = []
    for event in events:
        item = {
            "event_uuid": str(event.event_uuid),
            "occurred_at": event.occurred_at.isoformat(),
            "result": event.result,
            "failure_reasons": _failure_reasons(event.tag_values, event.failure_tag_config_snapshot) if event.result == FAIL else [],
            "cycle_time_seconds": _round(event.cycle_time_seconds),
            "cycle_start_at": event.cycle_start_at.isoformat() if event.cycle_start_at else None,
            "hour_bucket_start": event.hour_bucket_start.isoformat() if event.hour_bucket_start else None,
            "plc": {"id": event.plc.pk, "code": event.plc.plc_id, "name": event.plc.name},
            "station": {"id": event.station.pk, "name": event.station.name},
            "line": {"id": event.station.production_line.pk, "name": event.station.production_line.name},
            "plant": {"id": event.station.production_line.plant.pk, "name": event.station.production_line.plant.name},
        }
        if include_tag_values:
            item["tag_values"] = event.tag_values
        items.append(item)
    return {
        "scope": scope.describe(),
        "period": period.describe() if period else None,
        "events": items,
        "generated_at": timezone.now().isoformat(),
    }


def station_live(scope: Scope, include_private: bool) -> dict:
    now = timezone.now()
    plcs = list(
        _active_plcs(scope).prefetch_related(
            Prefetch("tags", queryset=PLCTag.objects.filter(is_active=True).order_by("id"), to_attr="active_tags")
        )[:MAX_LIVE_PLCS]
    )
    items = []
    for plc in plcs:
        snapshot = getattr(plc, "live_snapshot", None)
        values = snapshot.tag_values if snapshot else {}
        error = snapshot.last_error if snapshot else ""
        if not include_private and error:
            error = IPV4_PATTERN.sub("[redacted]", error)
        tags = []
        for tag in plc.active_tags:
            entry = {"name": tag.name, "role": tag.role, "data_type": tag.data_type, "value": values.get(tag.name)}
            if include_private:
                entry["address"] = tag.address
            tags.append(entry)
        item = {
            "id": plc.pk, "code": plc.plc_id, "name": plc.name, "protocol": plc.protocol,
            "station": {"id": plc.station.pk, "name": plc.station.name},
            "status": effective_status(snapshot, plc.station.polling_interval_ms, now),
            "reported_status": snapshot.connection_status if snapshot else None,
            "last_success_at": snapshot.last_success_at.isoformat() if snapshot and snapshot.last_success_at else None,
            "last_attempt_at": snapshot.last_attempt_at.isoformat() if snapshot and snapshot.last_attempt_at else None,
            "last_error": error,
            "stale_after_seconds": _stale_after_seconds(plc.station.polling_interval_ms),
            "tags": tags,
        }
        if include_private:
            item["ip_address"] = plc.ip_address
        items.append(item)
    payload = {
        "scope": scope.describe(),
        "plcs": items,
        "truncated": len(items) >= MAX_LIVE_PLCS,
        "collector": collector_status(),
        "generated_at": now.isoformat(),
    }
    if scope.station:
        station = scope.station
        payload["station"] = {
            "id": station.pk, "code": station.station_id, "name": station.name,
            "polling_interval_ms": station.polling_interval_ms,
            "ideal_cycle_time_seconds": _ideal(station.effective_ideal_cycle_time_seconds),
        }
        if include_private:
            data_table = getattr(station, "data_table", None)
            payload["station"]["table_name"] = data_table.table_name if data_table else None
    return payload


def hierarchy() -> dict:
    stations = Station.objects.filter(is_active=True).annotate(
        active_plc_count=Count("plcs", filter=Q(plcs__is_active=True))
    ).order_by("name")
    lines = ProductionLine.objects.filter(is_active=True).prefetch_related(
        Prefetch("stations", queryset=stations)
    ).order_by("name")
    plants = Plant.objects.filter(is_active=True).prefetch_related(Prefetch("lines", queryset=lines)).order_by("name")
    return {
        "plants": [
            {
                "id": plant.pk, "code": plant.plant_id, "name": plant.name,
                "lines": [
                    {
                        "id": line.pk, "code": line.line_id, "name": line.name,
                        "stations": [
                            {
                                "id": station.pk, "code": station.station_id, "name": station.name,
                                "ideal_cycle_time_seconds": _ideal(station.effective_ideal_cycle_time_seconds),
                                "polling_interval_ms": station.polling_interval_ms,
                                "active_plcs": station.active_plc_count,
                            }
                            for station in line.stations.all()
                        ],
                    }
                    for line in plant.lines.all()
                ],
            }
            for plant in plants
        ],
        "timezone": settings.PRODUCTION_REPORTING_TIMEZONE,
        "today": local_today().isoformat(),
    }
