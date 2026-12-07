"""Machine RUNNING / IDLE / UNKNOWN configuration, utilization analytics and idle alerts.

Machine state comes only from a PLC tag with role ``machine_state`` whose raw
values are mapped by the station's ``machine_state_config``. PASS/FAIL event
gaps are never used as machine idle time.

Aggregation: every PLC with a machine-state tag is one machine (the PLCs of a
station are independent testers, each emitting its own production events).
Durations are machine-seconds summed over machines, so station, line and
plant utilization are weighted by monitored time, never averaged percentages.

UNKNOWN time is the part of the elapsed machine time with no RUNNING/IDLE
observation (PLC disconnected, invalid signal, collector not running), so
RUNNING + IDLE + UNKNOWN = elapsed time always holds.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from core.models import MachineStateInterval, PLCTag, Station
from core.services.analytics import PRODUCTION_AGGREGATES, _cycle_time_metrics, _events, _round, _stale_after_seconds
from core.services.time_buckets import ONE_HOUR, hour_starts_between, reporting_timezone

RUNNING = MachineStateInterval.State.RUNNING
IDLE = MachineStateInterval.State.IDLE
UNKNOWN = MachineStateInterval.State.UNKNOWN
INT16_RANGE = range(-32768, 32768)
MAX_ALERT_THRESHOLD_SECONDS = 7 * 24 * 3600
# Recovered idle episodes stay in the alert feed this long so every open dashboard sees them.
RECOVERY_VISIBLE_FOR = timedelta(minutes=10)
NOT_CONFIGURED_MESSAGE = "Machine state tag not configured"


class MachineStateConfigError(ValueError):
    """Invalid station machine_state_config."""


def parse_machine_state_config(raw) -> dict | None:
    """Return the validated mapping, or None when machine state is not configured."""
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict):
        raise MachineStateConfigError("machine_state_config must be an object.")
    unknown = set(raw) - {"running_values", "stopped_values", "idle_alert_threshold_seconds"}
    if unknown:
        raise MachineStateConfigError(f"Unsupported machine_state_config field(s): {', '.join(sorted(unknown))}.")

    def values(key):
        items = raw.get(key)
        if (not isinstance(items, list) or not items
                or any(isinstance(item, bool) or not isinstance(item, int) or item not in INT16_RANGE for item in items)):
            raise MachineStateConfigError(f"{key} must be a non-empty list of INT16 integers.")
        return sorted(set(items))

    running, stopped = values("running_values"), values("stopped_values")
    if set(running) & set(stopped):
        raise MachineStateConfigError("running_values and stopped_values must not overlap.")
    threshold = raw.get("idle_alert_threshold_seconds")
    if threshold is not None and (
        isinstance(threshold, bool) or not isinstance(threshold, (int, float))
        or not 1 <= threshold <= MAX_ALERT_THRESHOLD_SECONDS
    ):
        raise MachineStateConfigError(
            f"idle_alert_threshold_seconds must be between 1 and {MAX_ALERT_THRESHOLD_SECONDS} seconds, or null."
        )
    return {"running_values": running, "stopped_values": stopped, "idle_alert_threshold_seconds": threshold}


def classify_machine_state(raw_value, config: dict) -> str:
    if raw_value in config["running_values"]:
        return RUNNING
    if raw_value in config["stopped_values"]:
        return IDLE
    return UNKNOWN


def idle_alert_threshold(config: dict) -> float:
    return float(config.get("idle_alert_threshold_seconds") or settings.MACHINE_IDLE_ALERT_THRESHOLD_SECONDS)


def max_observation_gap_seconds(polling_interval_ms: int) -> float:
    """Longest heartbeat gap still treated as continuous observation (same rule as a stale PLC)."""
    return _stale_after_seconds(polling_interval_ms)


def _station_config(station: Station) -> dict | None:
    try:
        return parse_machine_state_config(station.machine_state_config)
    except MachineStateConfigError:
        return None


def _configured_stations(scope) -> tuple[list[Station], dict[int, dict], dict[int, set[int]]]:
    """Active stations in scope, their valid configs, and the PLCs that carry a machine-state tag."""
    stations = list(
        Station.objects.filter(
            scope.station_filter(), is_active=True,
            production_line__is_active=True, production_line__plant__is_active=True,
        ).select_related("production_line__plant")
    )
    tagged: dict[int, set[int]] = {}
    for station_pk, plc_pk in PLCTag.objects.filter(
        role=PLCTag.TagRole.MACHINE_STATE, is_active=True, plc__is_active=True, plc__station__in=stations,
    ).values_list("plc__station_id", "plc_id"):
        tagged.setdefault(station_pk, set()).add(plc_pk)
    configs = {
        station.pk: config for station in stations
        if (config := _station_config(station)) is not None and station.pk in tagged
    }
    return stations, configs, {pk: plcs for pk, plcs in tagged.items() if pk in configs}


def _add_split_by_hour(totals: list[timedelta], start: datetime, end: datetime, origin: datetime) -> None:
    """Add [start, end) to hour buckets beginning at origin, splitting at every hour boundary."""
    while start < end:
        index = (start - origin) // ONE_HOUR
        edge = min(end, origin + (index + 1) * ONE_HOUR)
        totals[index] += edge - start
        start = edge


def _seconds(value: timedelta | None) -> float | None:
    return None if value is None else round(value.total_seconds(), 3)


def _figures(running, idle, elapsed) -> dict:
    monitored = running + idle
    utilization = round(running / monitored * 100, 2) if monitored else None
    return {
        "running_seconds": _seconds(running), "idle_seconds": _seconds(idle),
        "unknown_seconds": _seconds(elapsed - monitored), "monitored_seconds": _seconds(monitored),
        "elapsed_seconds": _seconds(elapsed), "utilization_percent": utilization,
        # Derived from utilization so the two always add up to exactly 100.
        "idle_percent": round(100 - utilization, 2) if utilization is not None else None,
    }


EMPTY_FIGURES = dict.fromkeys((
    "running_seconds", "idle_seconds", "unknown_seconds", "monitored_seconds",
    "elapsed_seconds", "utilization_percent", "idle_percent",
))


def _ref(obj, code_field):
    return {"id": obj.pk, "code": getattr(obj, code_field), "name": obj.name}


def idle_alerts(configs: dict[int, dict], now: datetime) -> list[dict]:
    """Idle episodes over their station's threshold: still idle, or recovered to RUNNING recently.

    Stateless and keyed by episode (interval id) and threshold, so refreshes and
    collector restarts never create a second alert for the same episode.
    """
    if not configs:
        return []
    rows = (
        MachineStateInterval.objects.filter(station_id__in=configs, state=IDLE)
        .filter(Q(ended_at__isnull=True) | Q(next_state=RUNNING, ended_at__gte=now - RECOVERY_VISIBLE_FOR))
        .select_related("plc", "station__production_line__plant")
        .order_by("started_at")
    )
    alerts = []
    for row in rows:
        threshold = idle_alert_threshold(configs[row.station_id])
        # Idle time stops at the last observation: an unobserved PLC is not "still idle".
        idle_seconds = (row.last_observed_at - row.started_at).total_seconds()
        if idle_seconds < threshold:
            continue
        if row.ended_at is not None:
            status, current = "recovered", RUNNING
        else:
            status = "active"
            stale = (now - row.last_observed_at).total_seconds() > max_observation_gap_seconds(
                row.station.polling_interval_ms)
            current = UNKNOWN if stale else IDLE
        station = row.station
        alerts.append({
            "id": f"{row.pk}:{threshold:g}", "episode_id": row.pk, "status": status, "current_state": current,
            "plant": _ref(station.production_line.plant, "plant_id"),
            "line": _ref(station.production_line, "line_id"),
            "station": _ref(station, "station_id"),
            "plc": _ref(row.plc, "plc_id"),
            "idle_started_at": row.started_at.isoformat(),
            "alerted_at": (row.started_at + timedelta(seconds=threshold)).isoformat(),
            "recovered_at": row.ended_at.isoformat() if row.ended_at else None,
            "idle_seconds": round(idle_seconds, 3),
            "threshold_seconds": threshold,
        })
    return alerts


def machine_utilization(scope, period, now: datetime | None = None) -> dict:
    now = now or timezone.now()
    stations, configs, tagged = _configured_stations(scope)
    elapsed_end = min(period.end, max(period.start, now))
    hours = list(hour_starts_between(period.start, period.end))
    running = [timedelta()] * len(hours)
    idle = [timedelta()] * len(hours)
    machines = set().union(*tagged.values()) if tagged else set()

    rows = MachineStateInterval.objects.filter(
        scope.station_filter("station__"), state__in=[RUNNING, IDLE],
        last_observed_at__gt=period.start, started_at__lt=elapsed_end,
    ).values_list("plc_id", "state", "started_at", "last_observed_at")
    for plc_pk, state, started_at, observed_until in rows.iterator(chunk_size=1000):
        # History is kept even if the PLC was reconfigured since; it still counts as a machine.
        machines.add(plc_pk)
        _add_split_by_hour(
            running if state == RUNNING else idle,
            max(started_at, period.start), min(observed_until, elapsed_end), period.start,
        )

    available = bool(configs) or bool(machines)
    # Same production and Average Cycle Time figures as the hourly production endpoint.
    production = {
        row["hour_bucket_start"]: row["total"]
        for row in _events(scope, period).values("hour_bucket_start").annotate(total=PRODUCTION_AGGREGATES["total"])
    }
    cycle_times = _cycle_time_metrics(scope, period)["by_hour"]
    tz = reporting_timezone()
    hourly = []
    for index, start in enumerate(hours):
        end = start + ONE_HOUR
        elapsed = max(timedelta(), min(end, elapsed_end) - start) * len(machines)
        local_start, local_end = start.astimezone(tz), end.astimezone(tz)
        hourly.append({
            "hour_start": local_start.isoformat(), "hour_end": local_end.isoformat(),
            "label": f"{local_start:%H:%M}–{local_end:%H:%M}",
            "is_current": start <= now < end, "is_future": start > now,
            **(_figures(running[index], idle[index], elapsed) if available else EMPTY_FIGURES),
            "total_production": production.get(start, 0),
            "avg_cycle_time_seconds": _round(cycle_times.get(start, {}).get("avg_cycle_time")),
        })
    elapsed_total = (elapsed_end - period.start) * len(machines)
    return {
        "scope": scope.describe(),
        "period": period.describe(),
        "date": period.date_from.isoformat(),
        "timezone": settings.PRODUCTION_REPORTING_TIMEZONE,
        "status": "available" if available else "not_configured",
        "message": None if available else NOT_CONFIGURED_MESSAGE,
        "configuration": {
            "stations": len(stations), "configured_stations": len(configs), "machines": len(machines),
            "default_idle_alert_threshold_seconds": float(settings.MACHINE_IDLE_ALERT_THRESHOLD_SECONDS),
        },
        "summary": _figures(sum(running, timedelta()), sum(idle, timedelta()), elapsed_total)
        if available else EMPTY_FIGURES,
        "hourly": hourly,
        "alerts": idle_alerts(configs, now),
        "generated_at": now.isoformat(),
    }
