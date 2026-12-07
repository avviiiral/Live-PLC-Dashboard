from django.utils import timezone

from core.models import Station, ProductionEvent


def production_inactivity_data(scope, now=None):
    """
    Return production-result inactivity for every active station in scope.
    Thresholds affect alerts only; stations without a threshold or history
    remain visible in the status response.
    """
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

        threshold = station.no_result_alert_threshold_seconds
        line = station.production_line
        plant = line.plant

        if latest_event is None:
            statuses.append({
                "id": f"station:{station.pk}:no-result",
                "station": {"id": station.pk, "name": station.name, "code": station.station_id},
                "line": {"id": line.pk, "name": line.name, "code": line.line_id},
                "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
                "last_result": None,
                "last_result_at": None,
                "elapsed_seconds": None,
                "threshold_seconds": threshold,
                "status": "no_data",
            })
            continue

        elapsed = max(0, int((now - latest_event.occurred_at).total_seconds()))
        status = "active" if threshold is not None and elapsed >= threshold else "normal"
        item = {
            "id": f"{station.pk}:{latest_event.pk}:{latest_event.occurred_at.isoformat()}",
            "station": {"id": station.pk, "name": station.name, "code": station.station_id},
            "line": {"id": line.pk, "name": line.name, "code": line.line_id},
            "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
            "last_result": latest_event.result,
            "last_result_at": latest_event.occurred_at.isoformat(),
            "elapsed_seconds": elapsed,
            "threshold_seconds": threshold,
            "status": status,
        }
        statuses.append(item)
        if status == "active":
            alerts.append(item)

    return {"statuses": statuses, "alerts": alerts}


def production_inactivity_alerts(scope, now=None):
    """Backward-compatible alert-only helper."""
    return production_inactivity_data(scope, now=now)["alerts"]
