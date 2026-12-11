"""Station production activity status and IDLE push notifications.

Production activity comes only from PASS/FAIL results of any PLC assigned to
the station; PLC connection health is reported separately. Both the dashboard
status and the push dispatcher evaluate stations with
``production_schedule.evaluate_station``, so a station is IDLE, and a push is
due, only after ``2 x ideal cycle time + 30 s`` of scheduled operating time
(shifts minus breaks and maintenance) without a result.
"""
import json
import logging
from collections import defaultdict

from django.db import transaction
from django.db.models import OuterRef, Prefetch, Subquery
from django.utils import timezone

from core.models import PLCDevice, ProductionEvent, Station, StationStatusNotification, UserProfile, WebPushSubscription
from core.services.production_schedule import (
    IDLE_GRACE_SECONDS, IDLE_MULTIPLIER, REPEAT_NOTIFICATION_SECONDS,
    evaluate_station, notifications_reached, schedule_prefetch,
)

logger = logging.getLogger(__name__)
RESULTS = [ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL]
# A dispatcher pass deletes the open episode of stations in these states.
EPISODE_ENDING_STATUSES = {"maintenance", "no_data"}


def monitored_stations():
    """Return active stations with schedule, PLC snapshots and latest PASS/FAIL result preloaded."""
    latest = ProductionEvent.objects.filter(station=OuterRef("pk"), result__in=RESULTS).order_by("-occurred_at", "-pk")
    return (
        Station.objects.filter(
            is_active=True, production_line__is_active=True, production_line__plant__is_active=True,
        )
        .select_related("production_line__plant")
        .prefetch_related(
            *schedule_prefetch(),
            Prefetch("plcs", queryset=PLCDevice.objects.filter(is_active=True).select_related("live_snapshot"),
                     to_attr="active_plcs"),
        )
        .annotate(
            last_result_at=Subquery(latest.values("occurred_at")[:1]),
            last_result=Subquery(latest.values("result")[:1]),
        )
    )


def _iso(value):
    return value.isoformat() if value else None


def _clock(value):
    return f"{value:%H:%M}"


def _episode_key(station, evaluation):
    # Same ids as before for maintenance / no data; dashboard toasts deduplicate on them.
    if evaluation.status in {"maintenance", "no_data", "not_configured"} or station.last_result_at is None:
        return evaluation.status.replace("_", "-")
    return station.last_result_at.isoformat()


def _status_item(station, evaluation, now):
    line, plant = station.production_line, station.production_line.plant
    config = evaluation.config
    shift, current_break = evaluation.current_shift, evaluation.current_break
    active = round(evaluation.active_idle_seconds, 3) if evaluation.active_idle_seconds is not None else None
    item = {
        "id": f"station:{station.pk}:{_episode_key(station, evaluation)}",
        "station": {"id": station.pk, "name": station.name, "code": station.station_id},
        "line": {"id": line.pk, "name": line.name, "code": line.line_id},
        "plant": {"id": plant.pk, "name": plant.name, "code": plant.plant_id},
        "last_result": station.last_result,
        "last_result_at": _iso(station.last_result_at),
        # Kept for existing consumers: the schedule-aware idle clock, like active_idle_seconds.
        "elapsed_seconds": active,
        "active_idle_seconds": active,
        "status": evaluation.status,
        "connection_status": _connection_status(station, now),
        "next_notification_at": _iso(evaluation.next_notification_at()),
        "effective_cycle_time_seconds": (
            float(config.cycle_time_seconds) if config.cycle_time_seconds is not None else None
        ),
        "idle_multiplier": IDLE_MULTIPLIER,
        "idle_grace_seconds": IDLE_GRACE_SECONDS,
        "idle_threshold_seconds": config.threshold_seconds,
        "cycle_time_mode": station.cycle_time_mode,
        "schedule_mode": station.schedule_mode,
        "effective_schedule_source": config.schedule_source,
        "current_shift": (
            {"name": shift.name, "start_time": _clock(shift.start), "end_time": _clock(shift.end)} if shift else None
        ),
        "current_break": (
            {"name": current_break.name, "start_time": _clock(current_break.start),
             "end_time": _clock(current_break.end)} if current_break else None
        ),
        "monitoring_enabled": evaluation.monitoring_enabled,
        "configuration_issues": config.issues,
    }
    if evaluation.status == "maintenance":
        item["maintenance_started_at"] = (
            station.maintenance_started_at.isoformat() if station.maintenance_started_at else None
        )
        item["maintenance_until"] = _iso(station.maintenance_until)
    return item



def _current_shift_idle_metrics(station, evaluation, now, result_times):
    """Return completed idle gaps accumulated during the active shift.

    The live gap after the latest result remains represented by the existing
    active idle timer. This KPI sums only completed result-to-result gaps,
    applying the idle threshold independently to each gap.
    """
    from datetime import timedelta

    from core.services.production_schedule import _occurrences, active_seconds, schedule_state

    config = evaluation.config
    shift, _ = schedule_state(config.shifts, config.timezone, now)
    threshold = config.threshold_seconds
    empty = {
        "current_shift_idle_seconds": None,
        "current_shift_scheduled_seconds": None,
        "current_shift_idle_percent": None,
    }
    if shift is None or threshold is None or evaluation.status in {"maintenance", "not_configured"}:
        return empty

    local_day = now.astimezone(config.timezone).date()
    bounds = None
    for candidate_day in (local_day - timedelta(days=1), local_day):
        for candidate_shift, start, end, _ in _occurrences(config.shifts, config.timezone, candidate_day):
            if candidate_shift == shift and start <= now < end:
                bounds = (start, min(end, now))
                break
        if bounds is not None:
            break
    if bounds is None:
        return empty

    shift_start, shift_end = bounds
    exclusions = evaluation.exclusions
    scheduled = active_seconds(config.shifts, config.timezone, shift_start, shift_end, exclusions)
    completed_results = [stamp for stamp in result_times if shift_start <= stamp < shift_end]
    idle_total = 0.0
    for previous, current in zip(completed_results, completed_results[1:]):
        eligible_gap = active_seconds(config.shifts, config.timezone, previous, current, exclusions)
        idle_total += max(0.0, eligible_gap - threshold)

    idle_total = round(idle_total, 3)
    scheduled = round(scheduled, 3)
    return {
        "current_shift_idle_seconds": idle_total,
        "current_shift_scheduled_seconds": scheduled,
        "current_shift_idle_percent": round(idle_total / scheduled * 100, 2) if scheduled > 0 else 0.0,
    }

def production_inactivity_data(scope, now=None):
    """Return the status of every active station in ``scope``, aggregating all of its PLCs."""
    now = now or timezone.now()
    stations = monitored_stations()
    if scope.station is not None:
        stations = stations.filter(pk=scope.station.pk)
    elif scope.line is not None:
        stations = stations.filter(production_line=scope.line)
    elif scope.plant is not None:
        stations = stations.filter(production_line__plant=scope.plant)

    station_list = list(stations)
    evaluations = [
        (station, evaluate_station(station, station.last_result_at, now))
        for station in station_list
    ]
    # One bulk event query keeps this KPI from adding per-station queries.
    result_times_by_station = defaultdict(list)
    active_configs = [
        evaluation.config for _, evaluation in evaluations
        if evaluation.current_shift is not None and evaluation.config.threshold_seconds is not None
    ]
    if active_configs:
        shift_starts = []
        from datetime import timedelta
        from core.services.production_schedule import _occurrences
        for _, evaluation in evaluations:
            config = evaluation.config
            if evaluation.current_shift is None or config.threshold_seconds is None:
                continue
            local_day = now.astimezone(config.timezone).date()
            found_start = None
            for candidate_day in (local_day - timedelta(days=1), local_day):
                for candidate_shift, start, end, _ in _occurrences(config.shifts, config.timezone, candidate_day):
                    if candidate_shift == evaluation.current_shift and start <= now < end:
                        found_start = start
                        break
                if found_start is not None:
                    break
            if found_start is not None:
                shift_starts.append(found_start)
        if shift_starts:
            for station_id, occurred_at in ProductionEvent.objects.filter(
                station_id__in=[station.pk for station, _ in evaluations],
                result__in=RESULTS,
                occurred_at__gte=min(shift_starts),
                occurred_at__lt=now,
            ).order_by("station_id", "occurred_at", "pk").values_list("station_id", "occurred_at"):
                result_times_by_station[station_id].append(occurred_at)

    statuses = []
    for station, evaluation in evaluations:
        item = _status_item(station, evaluation, now)
        item.update(_current_shift_idle_metrics(
            station, evaluation, now, result_times_by_station.get(station.pk, []),
        ))
        statuses.append(item)
    return {
        "statuses": statuses,
        "alerts": [item for item in statuses if item["status"] == "idle"],
        "thresholds": {
            "idle_multiplier": IDLE_MULTIPLIER,
            "idle_grace_seconds": IDLE_GRACE_SECONDS,
            "repeat_notification_seconds": REPEAT_NOTIFICATION_SECONDS,
        },
    }


def _connection_status(station, now):
    """Summarize PLC health independently from production activity."""
    plcs = station.active_plcs
    if not plcs:
        return "no_plcs"
    states = []
    stale_after = max(15, 3 * station.polling_interval_ms / 1000)
    for plc in plcs:
        snapshot = getattr(plc, "live_snapshot", None)
        if snapshot is None:
            states.append("unknown")
        elif snapshot.connection_status != PLCDevice.ConnectionStatus.CONNECTED:
            states.append(snapshot.connection_status.lower())
        elif snapshot.last_success_at is None or (now - snapshot.last_success_at).total_seconds() > stale_after:
            states.append("stale")
        else:
            states.append("connected")
    for state in ("connected", "stale", "error", "disconnected"):
        if state in states:
            return state
    return "unknown"


def production_inactivity_alerts(scope, now=None):
    """Compatibility helper returning the stations that are currently IDLE."""
    return production_inactivity_data(scope, now=now)["alerts"]


def dispatch_due_station_status_notifications(now=None, limit=200):
    """Send due IDLE push notifications, at most once per idle-ladder step.

    A checkpoint belongs to one idle episode (station + latest PASS/FAIL time)
    and stores how many ladder steps were sent: the first is due when the idle
    clock reaches the threshold, then one every 120 more eligible seconds.
    Each pass recomputes due times from the current configuration, so cycle
    time, shift, break, inheritance and maintenance changes apply on the next
    pass. A new result, active maintenance or a deactivated station ends the
    episode. Pushes are sent only while the station is IDLE inside a shift.
    """
    now = now or timezone.now()
    checkpoints = defaultdict(list)
    for checkpoint in StationStatusNotification.objects.all():
        checkpoints[checkpoint.station_id].append(checkpoint)

    stale_ids, due_station_ids = [], []
    for station in monitored_stations():
        evaluation = evaluate_station(station, station.last_result_at, now)
        current = None
        for checkpoint in checkpoints.pop(station.pk, []):
            if checkpoint.last_result_at != station.last_result_at or evaluation.status in EPISODE_ENDING_STATUSES:
                stale_ids.append(checkpoint.pk)
            else:
                current = checkpoint
        sent = current.notification_number if current else 0
        threshold = evaluation.config.threshold_seconds  # never None while monitoring is enabled
        if current and evaluation.monitoring_enabled and threshold is not None:
            due = evaluation.due_at(threshold + sent * REPEAT_NOTIFICATION_SECONDS)
            if due != current.next_due_at:
                current.next_due_at = due
                current.save(update_fields=["next_due_at", "updated_at"])
        if evaluation.status == "idle" and notifications_reached(
            evaluation.active_idle_seconds, threshold,
        ) > sent:
            due_station_ids.append(station.pk)
    # Checkpoints of stations, lines or plants that are no longer active.
    stale_ids += [checkpoint.pk for remaining in checkpoints.values() for checkpoint in remaining]
    if stale_ids:
        StationStatusNotification.objects.filter(pk__in=stale_ids).delete()

    deliveries = sent_episodes = 0
    for station_id in due_station_ids[:limit]:
        dispatch = _claim_notification(station_id, now)
        if dispatch is None:
            continue
        sent_episodes += 1
        # Re-read per episode and enforce the same plant/line boundary as the dashboard.
        subscriptions = WebPushSubscription.objects.filter(
            user__is_active=True,
        ).select_related("user", "user__profile")
        for subscription in subscriptions:
            if _subscription_can_access_station(subscription, dispatch):
                deliveries += _deliver(subscription, dispatch, now)
    return {"deliveries": deliveries, "due_episodes": sent_episodes}


def _claim_notification(station_id, now):
    """Advance one station's checkpoint under a row lock; return the push payload or None."""
    with transaction.atomic():
        station = monitored_stations().filter(pk=station_id).first()
        if station is None or station.last_result_at is None:
            return None
        # Re-evaluate under the lock: a concurrent pass or a new result may have changed the episode.
        evaluation = evaluate_station(station, station.last_result_at, now)
        threshold = evaluation.config.threshold_seconds
        # An idle status always has a configured threshold and a running idle clock.
        if evaluation.status != "idle" or threshold is None or evaluation.active_idle_seconds is None:
            return None
        checkpoint, _ = StationStatusNotification.objects.select_for_update().get_or_create(
            station_id=station_id, last_result_at=station.last_result_at,
        )
        reached = notifications_reached(evaluation.active_idle_seconds, threshold)
        if reached <= checkpoint.notification_number:
            return None
        checkpoint.notification_number = reached
        checkpoint.last_sent_at = now
        checkpoint.next_due_at = evaluation.due_at(threshold + reached * REPEAT_NOTIFICATION_SECONDS)
        checkpoint.save(update_fields=["notification_number", "last_sent_at", "next_due_at", "updated_at"])
    line = station.production_line
    return {
        "title": f"Station IDLE: {station.name}",
        "body": (
            f"{line.plant.name} / {line.name} · No production result for "
            f"{int(evaluation.active_idle_seconds)} s of scheduled production time "
            f"(threshold {int(threshold)} s)."
        ),
        "url": "/overview",
        "station_id": station.pk,
        "line_id": line.pk,
        "plant_id": line.plant_id,
        "status": "idle",
    }


def _subscription_can_access_station(subscription, station_scope):
    """Only send station details to users whose assigned plant/line contains it."""
    user = subscription.user
    if user.is_superuser:
        return True
    try:
        profile = user.profile
    except UserProfile.DoesNotExist:
        return False

    role_code = profile.role.code

    # Plant Head and Production Head can receive notifications
    # for any line inside their assigned plant scope.
    if role_code in {"PLANT_HEAD", "PRODUCTION_HEAD"}:
        return profile.assigned_lines.filter(
            plant_id=station_scope["plant_id"]
        ).exists()

    # HOD / Manager, Line Head and Maintenance must match
    # the exact assigned production line.
    if role_code in {"HOD_MANAGER", "LINE_HEAD", "MAINTENANCE"}:
        return profile.assigned_lines.filter(
            pk=station_scope["line_id"]
        ).exists()

    return False


def _deliver(subscription, payload, now):
    """Send one push; return 1 on success. Network I/O happens outside any DB transaction."""
    try:
        _send_web_push(subscription, payload)
    except Exception as exc:
        message = str(exc)[:2000]
        subscription.last_error = message
        subscription.save(update_fields=["last_error", "updated_at"])
        if "410" in message or "404" in message:
            subscription.delete()
        logger.warning("Web Push failed for subscription %s: %s", subscription.pk, message)
        return 0
    subscription.last_success_at = now
    subscription.last_error = ""
    subscription.save(update_fields=["last_success_at", "last_error", "updated_at"])
    return 1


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
