"""Email monitoring for station idle escalation and independent PLC outages."""
import logging
import time

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone

from core.models import (
    PLCDevice, PLCLiveSnapshot, ProductionEvent, ProductionLine, Station,
    StationIdleEmailLog, StationIdleEpisode, PLCConnectionEmailLog, PLCConnectionEpisode,
    LineCalibrationEmailLog,
)
from core.services.email_delivery import (
    deliver_locked_log, line_head_recipients, station_idle_recipients, superuser_recipients,
)
from core.services.time_buckets import local_today\nfrom core.services.production_schedule import (
    active_seconds, evaluate_station, maintenance_windows, moment_after, resolve_config, schedule_prefetch,
)

logger = logging.getLogger(__name__)
RESULTS = (ProductionEvent.Result.PASS, ProductionEvent.Result.FAIL)
def _station_levels():
    """Read escalation thresholds at call time so Django setting overrides apply."""
    return (
        (1, settings.STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS),
        (2, settings.STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS),
        (3, settings.STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS),
        (4, settings.STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS),
    )


def _latest_result_subquery():
    return ProductionEvent.objects.filter(
        station_id=OuterRef("pk"), result__in=RESULTS,
    ).order_by("-occurred_at", "-pk").values("occurred_at")[:1]


def _active_stations():
    return (
        Station.objects.filter(
            is_active=True, production_line__is_active=True, production_line__plant__is_active=True,
        )
        .select_related("production_line__plant")
        .prefetch_related(*schedule_prefetch())
        .annotate(last_result_at=Subquery(_latest_result_subquery()))
    )


def _station_is_confirmed_idle(station, now):
    if not station.last_result_at:
        return None
    evaluation = evaluate_station(station, station.last_result_at, now)
    if evaluation.status != "idle" or not evaluation.monitoring_enabled:
        return None
    return evaluation


def _maintenance_started_after(station, anchor, now):
    """Find a maintenance start that interrupted an email idle episode."""
    history = getattr(station, "prefetched_maintenance_intervals", ())
    starts = [
        item.started_at for item in history
        if anchor < item.started_at <= now
    ]
    legacy_start = station.maintenance_started_at
    if legacy_start is not None and anchor < legacy_start <= now:
        starts.append(legacy_start)
    return min(starts) if starts else None


def _latest_maintenance_end_after_result(station, now):
    """Return the most recent completed maintenance end after the last product result."""
    last_result_at = station.last_result_at
    if last_result_at is None:
        return None
    history = getattr(station, "prefetched_maintenance_intervals", ())
    ends = [
        item.ended_at for item in history
        if item.ended_at is not None
        and last_result_at < item.ended_at <= now
    ]
    legacy_start = station.maintenance_started_at
    legacy_end = station.maintenance_until
    if (
        legacy_start is not None and legacy_end is not None
        and last_result_at < legacy_end <= now
        and legacy_start < legacy_end
    ):
        ends.append(legacy_end)
    return max(ends) if ends else None


def _new_idle_episode_start(station, evaluation, now):
    """Compute the escalation clock start, resetting it to the end of maintenance."""
    maintenance_end = _latest_maintenance_end_after_result(station, now)
    if maintenance_end is not None and evaluation.active_idle_seconds is not None:
        threshold = evaluation.config.threshold_seconds or 0
        if evaluation.active_idle_seconds >= threshold:
            return maintenance_end
    threshold = evaluation.config.threshold_seconds or 0
    return moment_after(
        evaluation.config.shifts,
        evaluation.config.timezone,
        station.last_result_at,
        threshold,
        now,
        evaluation.exclusions,
    ) or now


def _email_payload(episode, level, now, station):
    line = station.production_line
    config = resolve_config(station)
    idle_seconds = active_seconds(
        config.shifts, config.timezone, episode.idle_started_at, now,
        exclusions=maintenance_windows(station, open_end=now),
    )
    context = {
        "plant_name": line.plant.name,
        "line_name": line.name,
        "station_name": station.name,
        "station_id": station.station_id,
        "idle_started_at": episode.idle_started_at,
        "idle_duration_minutes": int(idle_seconds // 60),
        "idle_duration_seconds": int(idle_seconds),
        "escalation_level": level,
        "last_result_at": station.last_result_at,
        "maintenance_status": "Not under maintenance",
        "required_action": "Inspect the station, investigate the production interruption and record maintenance when applicable.",
    }
    from django.template.loader import render_to_string
    subject = f"[IIoT 4.0] Station Idle Alert - {station.name} - {context['idle_duration_minutes']} min"
    html = render_to_string("emails/station_idle_alert.html", context)
    body = (
        f"{context['plant_name']} / {context['line_name']} / {station.name}\n"
        f"Station ID: {station.station_id}\n"
        f"Idle since: {episode.idle_started_at.isoformat()}\n"
        f"Duration: {context['idle_duration_minutes']} minutes\n"
        f"Escalation: {level}\n"
        f"Last production result: {context['last_result_at']}\n"
        f"Action: {context['required_action']}"
    )
    return subject, body, html


def _begin_station_episode(station, idle_started_at):
    try:
        with transaction.atomic():
            return StationIdleEpisode.objects.create(
                station=station,
                idle_started_at=idle_started_at,
                status=StationIdleEpisode.State.ACTIVE,
            )
    except IntegrityError:
        return StationIdleEpisode.objects.filter(
            station=station, status=StationIdleEpisode.State.ACTIVE,
        ).first()


def _end_station_episode(episode, now, maintenance=False):
    if episode is None:
        return
    episode.status = (
        StationIdleEpisode.State.MAINTENANCE if maintenance
        else StationIdleEpisode.State.RECOVERED
    )
    episode.recovered_at = now
    episode.maintenance_started_at = now if maintenance else episode.maintenance_started_at
    episode.save(update_fields=[
        "status", "recovered_at", "maintenance_started_at", "updated_at",
    ])


def _dispatch_station_episode(episode, now):
    # Reload an annotated station so last_result_at is fresh and available to the
    # status calculation and email template; episode.station is an unannotated FK.
    station = _active_stations().filter(pk=episode.station_id).first()
    if station is None:
        return 0
    evaluation = _station_is_confirmed_idle(station, now)
    if evaluation is None:
        return 0

    elapsed = active_seconds(
        evaluation.config.shifts,
        evaluation.config.timezone,
        episode.idle_started_at,
        now,
        exclusions=evaluation.exclusions,
    )
    sent = 0
    for level, due_seconds in _station_levels():
        if elapsed < due_seconds:
            continue
        recipients = station_idle_recipients(station, level)
        subject, body, html = _email_payload(episode, level, now, station)
        # Each recipient has its own durable idempotency record.
        for address in recipients:
            log, created = StationIdleEmailLog.objects.get_or_create(
                episode=episode,
                escalation_level=level,
                recipient=address,
                defaults={"next_retry_at": now},
            )
            if log.delivery_status == StationIdleEmailLog.Delivery.SENT:
                continue
            if not created and log.next_retry_at > now:
                continue
            if deliver_locked_log(StationIdleEmailLog, log.pk, subject, body, html, now=now):
                sent += 1
        # Advance the escalation only if all current recipient logs are delivered.
        level_logs = StationIdleEmailLog.objects.filter(episode=episode, escalation_level=level)
        if recipients and level_logs.filter(
            delivery_status=StationIdleEmailLog.Delivery.SENT,
        ).count() == len(recipients):
            episode.last_escalation_level = level
            episode.save(update_fields=["last_escalation_level", "updated_at"])
        elif not recipients:
            if episode.last_escalation_level < level:
                logger.error(
                    "No valid email recipients for station %s escalation level %s",
                    station.pk, level,
                )
                episode.last_escalation_level = level
                episode.save(update_fields=["last_escalation_level", "updated_at"])
            continue
        else:
            # A failed lower-level delivery must not block the next escalation.
            # Its recipient log remains retryable with its own backoff.
            continue
    return sent


def dispatch_station_idle_emails(now=None):
    """Create/close episodes and deliver due 15/30/45/60-minute escalations."""
    if not getattr(settings, "STATION_IDLE_EMAIL_ENABLED", False):
        return {"episodes_checked": 0, "deliveries": 0}
    now = now or timezone.now()
    deliveries = checked = 0
    for station in _active_stations():
        evaluation = (
            evaluate_station(station, station.last_result_at, now)
            if station.last_result_at else None
        )
        current = StationIdleEpisode.objects.filter(
            station=station, status=StationIdleEpisode.State.ACTIVE,
        ).first()

        # A maintenance interval can begin and end between two monitor polls.
        # Detect it from persisted history so the old episode is still closed.
        if current is not None:
            maintenance_started = _maintenance_started_after(
                station, current.idle_started_at, now,
            )
            if maintenance_started is not None:
                _end_station_episode(current, maintenance_started, maintenance=True)
                current = None

        if evaluation is None:
            _end_station_episode(current, now)
            continue

        if evaluation.status == "maintenance":
            maintenance_started = _maintenance_started_after(
                station, current.idle_started_at, now,
            ) if current else None
            _end_station_episode(
                current,
                maintenance_started or now,
                maintenance=True,
            )
            continue

        # Breaks and the gaps between shifts pause escalation time; they do not
        # terminate an otherwise continuous idle episode.
        if evaluation.status in {"on_break", "outside_shift"}:
            threshold = evaluation.config.threshold_seconds
            idle_elapsed = evaluation.active_idle_seconds
            if (
                current is None
                and idle_elapsed is not None
                and threshold is not None
                and idle_elapsed >= threshold
            ):
                current = _begin_station_episode(
                    station, _new_idle_episode_start(station, evaluation, now),
                )
            continue

        if evaluation.status != "idle":
            # LIVE means a new result or a changed threshold reset the condition.
            # NO_DATA and NOT_CONFIGURED are not confirmed idle states either.
            _end_station_episode(current, now)
            continue

        if current is None:
            current = _begin_station_episode(
                station, _new_idle_episode_start(station, evaluation, now),
            )
        if current is None:
            continue
        checked += 1
        deliveries += _dispatch_station_episode(current, now)
    return {"episodes_checked": checked, "deliveries": deliveries}

def _plc_schedules(plc):
    from core.services.production_schedule import resolve_config
    config = resolve_config(plc.station)
    # PLC connectivity timing depends on the operating schedule only. A missing
    # ideal cycle time disables station-idle monitoring, not PLC outage monitoring.
    return config.shifts, config.timezone


def _advance_plc_eligible_time(episode, plc, now):
    """Accrue shift time under a row lock so parallel monitor passes cannot double-count."""
    from core.services.production_schedule import active_seconds

    with transaction.atomic():
        locked = PLCConnectionEpisode.objects.select_for_update().get(pk=episode.pk)
        if locked.status != PLCConnectionEpisode.State.DISCONNECTED:
            return locked
        shifts, tz = _plc_schedules(plc)
        if not shifts:
            return locked
        start = locked.eligible_checkpoint_at or locked.disconnected_at
        if now <= start:
            return locked
        elapsed = active_seconds(shifts, tz, start, now)
        # Carry sub-second fractions across polls so a 30-second polling cadence
        # cannot lose fractional seconds at every persisted checkpoint.
        locked.eligible_disconnect_seconds += max(0, int(elapsed))
        locked.eligible_checkpoint_at = now
        locked.save(update_fields=[
            "eligible_disconnect_seconds", "eligible_checkpoint_at", "updated_at",
        ])
        return locked


def _plc_payload(episode, now):
    from django.template.loader import render_to_string
    from core.services.production_schedule import schedule_state

    plc = episode.plc_device
    station = plc.station
    line = station.production_line
    snapshot = getattr(plc, "live_snapshot", None)
    connection_status = snapshot.connection_status if snapshot else plc.connection_status
    last_success_at = snapshot.last_success_at if snapshot else plc.last_seen_at
    config = resolve_config(station)
    current_shift, current_break = schedule_state(config.shifts, config.timezone, now)
    shift_label = current_shift.name if current_shift else "Outside configured shift"
    if current_break:
        shift_label += f" (break: {current_break.name})"
    context = {
        "plant_name": line.plant.name,
        "line_name": line.name,
        "station_name": station.name,
        "station_id": station.station_id,
        "plc_name": plc.name,
        "plc_id": plc.plc_id,
        "connection_status": connection_status,
        "last_success_at": last_success_at,
        "disconnected_at": episode.disconnected_at,
        "eligible_minutes": episode.eligible_disconnect_seconds // 60,
        "threshold_minutes": episode.alert_threshold_seconds // 60,
        "current_shift": shift_label,
    }
    subject = f"[IIoT 4.0] PLC Disconnection Alert - {plc.name}"
    body = (
        f"{context['plant_name']} / {context['line_name']} / {context['station_name']}\n"
        f"PLC: {context['plc_name']} ({context['plc_id']})\n"
        f"Connection: {context['connection_status']}\n"
        f"Last successful communication: {context['last_success_at']}\n"
        f"Disconnection detected: {context['disconnected_at']}\n"
        f"Eligible shift time: {context['eligible_minutes']} minutes\n"
        f"Threshold: {context['threshold_minutes']} minutes\n"
        f"Current shift: {context['current_shift']}\n"
        "Action: Inspect PLC power, Ethernet link, network path and collector communication logs."
    )
    html = render_to_string("emails/plc_disconnection_alert.html", context)
    return subject, body, html

def _dispatch_plc_episode(episode, now):
    subject, body, html = _plc_payload(episode, now)
    delivered = 0
    recipients = superuser_recipients()
    if not recipients:
        logger.error("No active Super User email recipients for PLC episode %s", episode.pk)
        return 0
    for address in recipients:
        log, created = PLCConnectionEmailLog.objects.get_or_create(
            connection_episode=episode,
            recipient=address,
            defaults={"next_retry_at": now},
        )
        if log.delivery_status == PLCConnectionEmailLog.Delivery.SENT:
            continue
        if not created and log.next_retry_at > now:
            continue
        if deliver_locked_log(PLCConnectionEmailLog, log.pk, subject, body, html, now=now):
            delivered += 1
    if not PLCConnectionEmailLog.objects.filter(
        connection_episode=episode,
    ).exclude(delivery_status=PLCConnectionEmailLog.Delivery.SENT).exists():
        episode.alert_sent_at = now
        episode.status = PLCConnectionEpisode.State.ALERT_SENT
        episode.save(update_fields=["alert_sent_at", "status", "updated_at"])
    return delivered


def dispatch_plc_connection_emails(now=None):
    """Monitor each PLC independently and accumulate eligible shift seconds across restarts."""
    if not getattr(settings, "PLC_DISCONNECTION_EMAIL_ENABLED", False):
        return {"episodes_checked": 0, "deliveries": 0}
    now = now or timezone.now()
    threshold = int(settings.PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS)
    deliveries = checked = 0

    plcs = PLCDevice.objects.filter(
        is_active=True, station__is_active=True,
        station__production_line__is_active=True,
        station__production_line__plant__is_active=True,
    ).select_related("station__production_line__plant").prefetch_related(
        "station__shifts__breaks",
        "station__production_line__shifts__breaks",
        "station__maintenance_intervals",
    )
    snapshots = {
        item.plc_id: item
        for item in PLCLiveSnapshot.objects.filter(plc__in=plcs)
    }
    plc_states = {
        plc_id: (
            snapshot.connection_status,
            snapshot.last_success_at,
            snapshot.last_attempt_at,
        )
        for plc_id, snapshot in snapshots.items()
    }

    for plc in plcs:
        snapshot = snapshots.get(plc.pk)
        if snapshot is None:
            continue
        reported_status, last_success_at, last_attempt_at = plc_states[plc.pk]
        if reported_status == PLCDevice.ConnectionStatus.UNKNOWN:
            continue
        connected = (
            reported_status == PLCDevice.ConnectionStatus.CONNECTED
            and last_success_at is not None
            and (now - last_success_at).total_seconds()
                <= max(15, 3 * plc.station.polling_interval_ms / 1000)
        )
        episode = PLCConnectionEpisode.objects.filter(
            plc_device=plc,
            status__in=[
                PLCConnectionEpisode.State.DISCONNECTED,
                PLCConnectionEpisode.State.ALERT_SENT,
            ],
        ).first()
        if connected:
            if episode:
                episode.status = PLCConnectionEpisode.State.RECOVERED
                episode.recovered_at = now
                episode.last_connected_at = last_success_at
                episode.save(update_fields=["status", "recovered_at", "last_connected_at", "updated_at"])
            continue

        if episode is None:
            # A disconnect episode begins at the last successful communication;
            # the first failed attempt alone must not inflate the outage timer.
            disconnected_at = last_success_at or last_attempt_at or now
            try:
                with transaction.atomic():
                    episode = PLCConnectionEpisode.objects.create(
                        plc_device=plc,
                        disconnected_at=disconnected_at,
                        last_connected_at=last_success_at,
                        eligible_checkpoint_at=disconnected_at,
                        alert_threshold_seconds=threshold,
                    )
            except IntegrityError:
                episode = PLCConnectionEpisode.objects.filter(
                    plc_device=plc,
                    status__in=[
                        PLCConnectionEpisode.State.DISCONNECTED,
                        PLCConnectionEpisode.State.ALERT_SENT,
                    ],
                ).first()
            if episode is None:
                continue
        checked += 1
        if episode.status == PLCConnectionEpisode.State.DISCONNECTED:
            episode = _advance_plc_eligible_time(episode, plc, now)
            if episode.eligible_disconnect_seconds >= episode.alert_threshold_seconds:
                deliveries += _dispatch_plc_episode(episode, now)

    return {"episodes_checked": checked, "deliveries": deliveries}



def dispatch_calibration_per_piece_emails(now=None):
    """Alert assigned Line Heads once per line/production day when total cycles / PASS > threshold."""
    if not getattr(settings, "CALIBRATION_PER_PIECE_EMAIL_ENABLED", False):
        return {"lines_checked": 0, "deliveries": 0}

    now = now or timezone.now()
    production_date = local_today()
    threshold = float(settings.CALIBRATION_PER_PIECE_EMAIL_THRESHOLD)
    checked = deliveries = 0

    lines = ProductionLine.objects.filter(
        is_active=True, plant__is_active=True,
    ).select_related("plant").order_by("id")

    for line in lines.iterator(chunk_size=200):
        totals = ProductionEvent.objects.filter(
            production_line=line,
            production_date=production_date,
        ).aggregate(
            total=Count("id"),
            passed=Count("id", filter=Q(result=ProductionEvent.Result.PASS)),
        )
        total_cycles = totals["total"] or 0
        passed_cycles = totals["passed"] or 0
        if passed_cycles <= 0:
            continue

        calibration_per_piece = total_cycles / passed_cycles
        if calibration_per_piece <= threshold:
            continue

        checked += 1
        recipients = line_head_recipients(line)
        if not recipients:
            logger.error(
                "No active Line Head email recipients assigned to line %s for calibration alert.",
                line.pk,
            )
            continue

        subject = (
            f"[IIoT 4.0] High Calibration Per Piece - {line.name} "
            f"({calibration_per_piece:.2f})"
        )
        body = (
            f"Plant: {line.plant.name}\\n"
            f"Production line: {line.name}\\n"
            f"Production date: {production_date.isoformat()}\\n"
            f"Avg. Calibration Per Piece: {calibration_per_piece:.2f}\\n"
            f"Threshold: greater than {threshold:.2f}\\n"
            f"Total cycles: {total_cycles}\\n"
            f"PASS cycles: {passed_cycles}\\n\\n"
            "Please review the line's production performance and investigate the "
            "elevated calibration-per-piece value."
        )

        for address in recipients:
            log, _ = LineCalibrationEmailLog.objects.get_or_create(
                production_line=line,
                production_date=production_date,
                recipient=address,
                defaults={
                    "calibration_per_piece": calibration_per_piece,
                    "total_cycles": total_cycles,
                    "passed_cycles": passed_cycles,
                    "threshold": threshold,
                    "next_retry_at": now,
                },
            )
            if log.delivery_status == LineCalibrationEmailLog.Delivery.SENT:
                continue
            if log.next_retry_at > now:
                continue
            if deliver_locked_log(
                LineCalibrationEmailLog, log.pk, subject, body, None, now=now,
            ):
                deliveries += 1

    return {"lines_checked": checked, "deliveries": deliveries}

def dispatch_all_email_notifications(now=None):
    """Run the two monitors independently so one exception cannot starve the other."""
    now = now or timezone.now()
    result = {}
    for name, function in (
        ("station_idle", dispatch_station_idle_emails),
        ("plc_connection", dispatch_plc_connection_emails),
        ("calibration_per_piece", dispatch_calibration_per_piece_emails),\n        ("calibration_per_piece", dispatch_calibration_per_piece_emails),
    ):
        try:
            result[name] = function(now=now)
        except Exception:
            logger.exception("Email notification monitor '%s' failed.", name)
            result[name] = {"error": "See server logs for details."}
    return result
