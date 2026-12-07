
from django.utils import timezone

from core.models import Station, ProductionEvent


def production_inactivity_alerts(scope, now=None):
    """
    Detect stations where no PASS or FAIL production result
    has been recorded within the configured station threshold.

    This is based on production event gaps, not PLC state tags.
    """
    now = now or timezone.now()

    stations = Station.objects.filter(
        is_active=True,
        no_result_alert_threshold_seconds__isnull=False,
        production_line__is_active=True,
        production_line__plant__is_active=True,
    ).select_related(
        "production_line",
        "production_line__plant",
    )

    if scope.station is not None:
        stations = stations.filter(pk=scope.station.pk)
    elif scope.line is not None:
        stations = stations.filter(production_line=scope.line)
    elif scope.plant is not None:
        stations = stations.filter(production_line__plant=scope.plant)

    alerts = []

    for station in stations:
        threshold = station.no_result_alert_threshold_seconds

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

        # No production event has ever been recorded.
        # Do not start an inactivity timer without a known baseline.
        if latest_event is None:
            continue

        elapsed = max(
            0,
            int((now - latest_event.occurred_at).total_seconds())
        )

        if elapsed < threshold:
            continue

        line = station.production_line
        plant = line.plant

        alerts.append({
            "id": (
                f"{station.pk}:"
                f"{latest_event.pk}:"
                f"{latest_event.occurred_at.isoformat()}"
            ),
            "station": {
                "id": station.pk,
                "name": station.name,
                "code": station.station_id,
            },
            "line": {
                "id": line.pk,
                "name": line.name,
                "code": line.line_id,
            },
            "plant": {
                "id": plant.pk,
                "name": plant.name,
                "code": plant.plant_id,
            },
            "last_result": latest_event.result,
            "last_result_at": latest_event.occurred_at.isoformat(),
            "elapsed_seconds": elapsed,
            "threshold_seconds": threshold,
            "status": "active",
        })

    return alerts
