"""Station production activity status derived from the latest PASS/FAIL event.

This status is intentionally distinct from physical machine-state telemetry:
a station is considered LIVE while any PLC assigned to it has produced a
PASS/FAIL event within the last minute.
"""
from datetime import timedelta

import json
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
            "last_result": None,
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


def dispatch_due_station_status_notifications(now=None, limit=200):
    """Send due idle/repeat notifications and persist the next due time.

    Safe across dispatcher restarts: each station/last-result timestamp has
    one durable checkpoint row. When a newer result exists, the old episode
    is discarded and no further notification is sent for it.
    """
    from django.conf import settings
    from django.db import transaction
    from django.utils import timezone
    from core.models import StationStatusNotification, WebPushSubscription, Station
    import logging
    logger = logging.getLogger(__name__)
    now = now or timezone.now()
    first = timedelta(seconds=settings.STATION_STATUS_FIRST_ALERT_SECONDS)
    repeat = timedelta(seconds=settings.STATION_STATUS_REPEAT_SECONDS)
    live = timedelta(seconds=settings.STATION_STATUS_LIVE_SECONDS)
    delivered = 0

    latest_rows = ProductionEvent.objects.filter(
        station__is_active=True, station__production_line__is_active=True,
        station__production_line__plant__is_active=True,
        result__in=[ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL],
    ).values("station_id").annotate(last_result_at=Max("occurred_at"))
    latest_by_station = {row["station_id"]: row["last_result_at"] for row in latest_rows}

    # Seed the current episode at the exact first-notification due time.
    for station_id, last_result_at in latest_by_station.items():
        if now - last_result_at <= live:
            continue
        if now - last_result_at <= first:
            continue
        StationStatusNotification.objects.get_or_create(
            station_id=station_id, last_result_at=last_result_at,
            defaults={"next_due_at": last_result_at + first},
        )

    due_ids = list(StationStatusNotification.objects.filter(
        next_due_at__lte=now, station__is_active=True,
        station__production_line__is_active=True, station__production_line__plant__is_active=True,
    ).order_by("next_due_at").values_list("pk", flat=True)[:limit])
    for checkpoint_id in due_ids:
        with transaction.atomic():
            checkpoint = (StationStatusNotification.objects.select_for_update()
                          .select_related("station__production_line__plant")
                          .filter(pk=checkpoint_id).first())
            if checkpoint is None:
                continue
            latest = ProductionEvent.objects.filter(
                station_id=checkpoint.station_id,
                result__in=[ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL],
            ).aggregate(last_result_at=Max("occurred_at"))["last_result_at"]
            if latest is None or latest != checkpoint.last_result_at or now - latest <= live:
                checkpoint.delete()
                continue
            # Recipient policy: superusers and Plant/Production Heads receive
            # plant-wide alerts; Line Heads receive only assigned-line alerts;
            # Maintenance users are subscribed for relevant operational alerts.
            from core.models import UserProfile
            recipients = []
            for profile in UserProfile.objects.select_related("user", "role").prefetch_related("assigned_lines"):
                if not profile.user.is_active:
                    continue
                code = profile.role.code
                allowed = (
                    profile.user.is_superuser
                    or code in {"PLANT_HEAD", "PRODUCTION_HEAD"} and
                       profile.user.profile.role.code in {"PLANT_HEAD", "PRODUCTION_HEAD"}
                    or code in {"LINE_HEAD", "MAINTENANCE"} and
                       profile.assigned_lines.filter(pk=station.production_line_id).exists()
                )
                if allowed:
                    recipients.append(profile.user_id)
            if not recipients:
                recipients = [user_id for user_id in WebPushSubscription.objects.filter(
                    user__is_active=True, user__is_superuser=True
                ).values_list("user_id", flat=True).distinct()]
            subscriptions = list(WebPushSubscription.objects.filter(user_id__in=recipients))
            station = checkpoint.station
            payload = {
                "title": f"Station IDLE: {station.name}",
                "body": f"{station.production_line.plant.name} / {station.production_line.name} · No production result for {int((now - latest).total_seconds())} seconds.",
                "url": f"/overview?plant={station.production_line.plant_id}&line={station.production_line_id}&station={station.pk}",
                "station_id": station.pk, "status": "idle",
            }
            sent = 0
            for subscription in subscriptions:
                try:
                    _send_web_push(subscription, payload)
                    subscription.last_success_at = now
                    subscription.last_error = ""
                    subscription.save(update_fields=["last_success_at", "last_error", "updated_at"])
                    sent += 1
                except Exception as exc:
                    message = str(exc)[:2000]
                    subscription.last_error = message
                    subscription.save(update_fields=["last_error", "updated_at"])
                    if "410" in message or "404" in message:
                        subscription.delete()
                    logger.warning("Web Push failed for subscription %s: %s", subscription.pk, message)
            checkpoint.notification_number += 1
            checkpoint.last_sent_at = now
            checkpoint.next_due_at = latest + first + repeat * checkpoint.notification_number
            checkpoint.save(update_fields=["notification_number", "last_sent_at", "next_due_at", "updated_at"])
            delivered += sent
    return {"deliveries": delivered, "due_episodes": len(due_ids)}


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
