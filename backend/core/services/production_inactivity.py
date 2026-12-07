from django.utils import timezone

from core.models import Station, ProductionEvent


def production_inactivity_data(scope, now=None):
    """
    Return elapsed time since each station's latest PASS/FAIL result,
    plus threshold alerts. This measures production-result inactivity,
    not physical machine idle time.
    """
    now = now or timezone.now()

    stations = Station.objects.filter(
        is_active=True,
        no_result_alert_threshold_seconds__isnull=False,
        production_line__is_active=True,
        production_line__plant__is_active=True,
    ).select_related("production_line", "production_line__plant")

    if scope.station is not None:
        stations = stations.filter(pk=scope.station.pk)
    elif scope.line is not None:
        stations = stations.filter(production_line=scope.line)
    elif scope.plant is not None:
        stations = stations.filter(production_line__plant=scope.plant)

    statuses = []
    alerts = []

    for station in stations:
        latest_event = (
            ProductionEvent.objects
            .filter(
                station=station,
                result__in=[
                    ProductionEvent.Result.PASS,
                    ProductionEvent.Result.FAIL,
                ],
            )
            .order_by("-occurred_at", "-pk")
            .first()
        )

        # Without a previous result there is no reliable starting timestamp.
        if latest_event is None:
            continue

        threshold = station.no_result_alert_threshold_seconds
        elapsed = max(0, int((now - latest_event.occurred_at).total_seconds()))
        line = station.production_line
        plant = line.plant

        item = {
            "id": f"{station.pk}:{latest_event.pk}:{latest_event.occurred_at.isoformat()}",
            "station": {"id": station.pk, "name": station.name, "code": station.station_id},
            "line": {"id": line.pk, "name": line.name, "code": line.line_id},
            "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
            "last_result": latest_event.result,
            "last_result_at": latest_event.occurred_at.isoformat(),
            "elapsed_seconds": elapsed,
            "threshold_seconds": threshold,
            "status": "active" if elapsed >= threshold else "normal",
        }
        statuses.append(item)
        if elapsed >= threshold:
            alerts.append(item)

    return {"statuses": statuses, "alerts": alerts}


def production_inactivity_alerts(scope, now=None):
    """Backward-compatible alert-only helper."""
    return production_inactivity_data(scope, now=now)["alerts"]
