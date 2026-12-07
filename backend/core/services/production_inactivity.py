"""Station production activity status derived from the latest PASS/FAIL event.

This status is intentionally distinct from physical machine-state telemetry:
a station is considered LIVE while any PLC assigned to it has produced a
PASS/FAIL event within the last minute.
"""
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from core.models import ProductionEvent, Station, PLCDevice, PLCLiveSnapshot

LIVE_THRESHOLD_SECONDS = settings.STATION_STATUS_LIVE_SECONDS
FIRST_ALERT_SECONDS = settings.STATION_STATUS_FIRST_ALERT_SECONDS
REPEAT_ALERT_SECONDS = settings.STATION_STATUS_REPEAT_ALERT_SECONDS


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
    latest_results = {}
    for event in ProductionEvent.objects.filter(
        station__in=stations,
        result__in=[ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL],
    ).select_related("station").order_by("station_id", "-occurred_at", "-pk"):
        latest_results.setdefault(event.station_id, event.result)

    statuses = []
    alerts = []
    for station in stations:
        line = station.production_line
        plant = line.plant
        last_result_at = latest_by_station.get(station.pk)
        if last_result_at is None:
            statuses.append({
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
            })
            continue

        elapsed = max(0.0, (now - last_result_at).total_seconds())
        current_status = "live" if elapsed <= LIVE_THRESHOLD_SECONDS else "idle"
        item = {
            "id": f"station:{station.pk}:{last_result_at.isoformat()}",
            "station": {"id": station.pk, "name": station.name, "code": station.station_id},
            "line": {"id": line.pk, "name": line.name, "code": line.line_id},
            "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
            "last_result": latest_results.get(station.pk),
            "last_result_at": last_result_at.isoformat(),
            "elapsed_seconds": round(elapsed, 3),
            "status": current_status,
            "connection_status": _connection_status(station, now),
            "next_notification_at": (
                last_result_at + timedelta(seconds=FIRST_ALERT_SECONDS)
            ).isoformat() if elapsed < FIRST_ALERT_SECONDS else (
                last_result_at + timedelta(
                    seconds=FIRST_ALERT_SECONDS +
                    (int((elapsed - FIRST_ALERT_SECONDS) // REPEAT_ALERT_SECONDS) + 1) * REPEAT_ALERT_SECONDS
                )
            ).isoformat() if current_status == "idle" else None,
        }
        statuses.append(item)
        if current_status == "idle" and elapsed > FIRST_ALERT_SECONDS:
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


def dispatch_due_station_status_notifications(now=None, limit=200):
    """Send due IDLE push notifications once per station and repeat interval.

    A checkpoint belongs to the exact latest PASS/FAIL timestamp. Any new
    event invalidates the old episode before another push is sent.
    """
    from core.models import StationStatusNotification, WebPushSubscription
    now = now or timezone.now()
    first = timedelta(seconds=FIRST_ALERT_SECONDS)
    repeat = timedelta(seconds=REPEAT_ALERT_SECONDS)
    live = timedelta(seconds=LIVE_THRESHOLD_SECONDS)

    latest_rows = ProductionEvent.objects.filter(
        station__is_active=True,
        station__production_line__is_active=True,
        station__production_line__plant__is_active=True,
        result__in=[ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL],
    ).values("station_id").annotate(last_result_at=Max("occurred_at"))

    # Create checkpoints before the first due time so the first alert is sent
    # at last_result + 120 seconds, not 5 seconds late on the next loop.
    for row in latest_rows:
        if now - row["last_result_at"] > live:
            StationStatusNotification.objects.get_or_create(
                station_id=row["station_id"],
                last_result_at=row["last_result_at"],
                defaults={"next_due_at": row["last_result_at"] + first},
            )

    due_ids = list(StationStatusNotification.objects.filter(
        next_due_at__lte=now,
        station__is_active=True,
        station__production_line__is_active=True,
        station__production_line__plant__is_active=True,
    ).order_by("next_due_at").values_list("pk", flat=True)[:limit])

    deliveries = 0
    for checkpoint_id in due_ids:
        # Read the current episode and advance its due time atomically. Sending
        # occurs after commit so network latency never holds a DB row lock.
        with transaction.atomic():
            checkpoint = (
                StationStatusNotification.objects.select_for_update()
                .select_related("station__production_line__plant")
                .filter(pk=checkpoint_id).first()
            )
            if checkpoint is None or checkpoint.next_due_at > now:
                continue
            latest = ProductionEvent.objects.filter(
                station_id=checkpoint.station_id,
                result__in=[ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL],
            ).aggregate(last_result_at=Max("occurred_at"))["last_result_at"]
            if latest is None or latest != checkpoint.last_result_at or now - latest <= live:
                checkpoint.delete()
                continue
            station = checkpoint.station
            checkpoint.notification_number += 1
            checkpoint.last_sent_at = now
            checkpoint.next_due_at = latest + first + repeat * checkpoint.notification_number
            checkpoint.save(update_fields=["notification_number", "last_sent_at", "next_due_at", "updated_at"])
            subscriptions = list(WebPushSubscription.objects.filter(user__is_active=True).select_related("user"))
            dispatch = {
                "checkpoint_id": checkpoint.pk,
                "station_id": station.pk,
                "last_result_at": latest,
                "notification_number": checkpoint.notification_number,
                "title": f"Station IDLE: {station.name}",
                "body": (
                    f"{station.production_line.plant.name} / {station.production_line.name} · "
                    f"No production result for {int((now - latest).total_seconds())} seconds."
                ),
            }

        # Send to the subscription snapshot captured with the checkpoint.
        payload = {
            "title": dispatch["title"],
            "body": dispatch["body"],
            "url": "/overview",
            "station_id": dispatch["station_id"],
            "status": "idle",
        }
        for subscription in subscriptions:
            try:
                _send_web_push(subscription, payload)
                subscription.last_success_at = now
                subscription.last_error = ""
                subscription.save(update_fields=["last_success_at", "last_error", "updated_at"])
                deliveries += 1
            except Exception as exc:
                message = str(exc)[:2000]
                subscription.last_error = message
                subscription.save(update_fields=["last_error", "updated_at"])
                if "410" in message or "404" in message:
                    subscription.delete()
                logging.getLogger(__name__).warning(
                    "Web Push failed for subscription %s: %s", subscription.pk, message
                )

    return {"deliveries": deliveries, "due_episodes": len(due_ids)}

def _send_web_push(subscription, payload):
    from django.conf import settings
    from pywebpush import webpush
    if not settings.WEB_PUSH_VAPID_PUBLIC_KEY or not settings.WEB_PUSH_VAPID_PRIVATE_KEY:
        raise RuntimeError("Web Push VAPID keys are not configured.")
    webpush(
        subscription_info={
            "endpoint": subscription.endpoint,
            "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
        },
        data=json.dumps(payload),
        vapid_private_key=settings.WEB_PUSH_VAPID_PRIVATE_KEY,
        vapid_claims={"sub": settings.WEB_PUSH_VAPID_CLAIMS_EMAIL},
    )
