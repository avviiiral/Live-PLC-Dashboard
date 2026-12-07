"""Station production activity status derived from the latest PASS/FAIL event.

This status is intentionally distinct from physical machine-state telemetry:
a station is considered LIVE while any PLC assigned to it has produced a
PASS/FAIL event within the last minute.
"""
from datetime import timedelta

from django.db.models import Max
from django.utils import timezone

from core.models import ProductionEvent, Station

LIVE_THRESHOLD_SECONDS = 60
FIRST_ALERT_SECONDS = 120
REPEAT_ALERT_SECONDS = 120


def production_inactivity_data(scope, now=None):
    """Return station statuses in scope, aggregating production across all PLCs."""
    now = now or timezone.now()
    stations = Station.objects.filter(
        is_active=True,
        production_line__is_active=True,
        production_line__plant__is_active=True,
    ).select_related("production_line", "production_line__plant")

    if scope.station is not None:
        stations = stations.filter(pk=scope.station.pk)
    elif scope.line is not None:
        stations = stations.filter(production_line=scope.line)
    elif scope.plant is not None:
        stations = stations.filter(production_line__plant=scope.plant)

    latest_by_station = {
        row["station_id"]: row["last_result_at"]
        for row in ProductionEvent.objects.filter(
            station__in=stations,
            result__in=[ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL],
        ).values("station_id").annotate(last_result_at=Max("occurred_at"))
    }

    statuses = []
    alerts = []
    for station in stations:
        line = station.production_line
        plant = line.plant
        latest = latest_by_station.get(station.pk)
        if latest is None:
            # No baseline: do not invent an idle duration or alert.
            status = {
                "id": f"station:{station.pk}:no-data",
                "station": {"id": station.pk, "name": station.name, "code": station.station_id},
                "line": {"id": line.pk, "name": line.name, "code": line.line_id},
                "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
                "last_result": None,
                "last_result_at": None,
                "elapsed_seconds": None,
                "status": "no_data",
                "connection_status": _connection_status(station, now),
                "next_notification_at": None,
            }
            statuses.append(status)
            continue

        last_result_at = latest["last_result_at"]
        elapsed = max(0.0, (now - last_result_at).total_seconds())
        current_status = "live" if elapsed <= LIVE_THRESHOLD_SECONDS else "idle"
        item = {
            "id": f"station:{station.pk}:{last_result_at.isoformat()}",
            "station": {"id": station.pk, "name": station.name, "code": station.station_id},
            "line": {"id": line.pk, "name": line.name, "code": line.line_id},
            "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
            "last_result": None,
            "last_result_at": last_result_at.isoformat(),
            "elapsed_seconds": round(elapsed, 3),
            "status": current_status,
            "connection_status": _connection_status(station, now),
            "next_notification_at": (
                (last_result_at + timedelta(seconds=FIRST_ALERT_SECONDS)).isoformat()
                if elapsed < FIRST_ALERT_SECONDS else
                (last_result_at + timedelta(seconds=(FIRST_ALERT_SECONDS +
                    int((elapsed - FIRST_ALERT_SECONDS) // REPEAT_ALERT_SECONDS + 1) * REPEAT_ALERT_SECONDS))).isoformat()
            ) if current_status == "idle" else None,
        }
        statuses.append(item)
        if current_status == "idle" and elapsed >= FIRST_ALERT_SECONDS:
            item["idle_duration_seconds"] = round(elapsed, 3)
            alerts.append(item)

    return {
        "statuses": statuses,
        "alerts": alerts,
        "thresholds": {
            "live_seconds": LIVE_THRESHOLD_SECONDS,
            "first_notification_seconds": FIRST_ALERT_SECONDS,
            "repeat_notification_seconds": REPEAT_ALERT_SECONDS,
        },
    }


def _connection_status(station, now):
    """Summarize PLC health independently from production activity."""
    from core.models import PLCDevice, PLCLiveSnapshot

    plcs = list(PLCDevice.objects.filter(station=station, is_active=True))
    if not plcs:
        return "no_plcs"
    snapshots = {
        row.plc_id: row for row in PLCLiveSnapshot.objects.filter(plc__in=plcs)
    }
    states = []
    for plc in plcs:
        snapshot = snapshots.get(plc.pk)
        if snapshot is None:
            states.append("unknown")
        elif snapshot.connection_status != PLCDevice.ConnectionStatus.CONNECTED:
            states.append(snapshot.connection_status.lower())
        elif snapshot.last_success_at is None or (
            now - snapshot.last_success_at
        ).total_seconds() > max(15, 3 * plc.station.polling_interval_ms / 1000):
            states.append("stale")
        else:
            states.append("connected")
    if "connected" in states:
        return "connected"
    if "stale" in states:
        return "stale"
    if "error" in states:
        return "error"
    if "disconnected" in states:
        return "disconnected"
    return "unknown"


def production_inactivity_alerts(scope, now=None):
    """Compatibility helper returning stations currently past the first alert threshold."""
    return production_inactivity_data(scope, now=now)["alerts"]
