from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import (
    PLCConnectionEmailLog, PLCConnectionEpisode, PLCLiveSnapshot,
    Role, StationIdleEmailLog, StationIdleEpisode, StationMaintenanceInterval, UserProfile,
)
from core.services.email_delivery import deliver_locked_log
from core.services.email_monitor import (
    _station_levels, dispatch_plc_connection_emails, dispatch_station_idle_emails,
)
from core.tests.factories import add_shift, ist, make_event, make_station, set_line_cycle_time


NOW = ist(2026, 12, 7, 12, 0)


def account(username, email, role_code=None, lines=(), superuser=False):
    user = User.objects.create_user(
        username=username, email=email, password="test-password", is_superuser=superuser,
    )
    if role_code:
        role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": role_code})
        profile = UserProfile.objects.create(user=user, role=role)
        profile.assigned_lines.set(lines)
    return user


@override_settings(
    STATION_IDLE_EMAIL_ENABLED=True,
    # Keep the escalation ladder deterministic even when a developer's .env
    # defines shorter values. These email thresholds are independent of the
    # station's configurable UI idle timeout.
    STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS=900,
    STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS=1800,
    STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS=2700,
    STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS=3600,
    PLC_DISCONNECTION_EMAIL_ENABLED=True,
    PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS=1800,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="IIoT 4.0 <alerts@example.test>",
)
class StationIdleEmailTests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01", "PLC_02"))
        set_line_cycle_time(self.station, 30)
        # The mail escalation ladder starts after the configured station idle timeout.
        self.station.no_result_alert_threshold_seconds = 90
        self.station.save(update_fields=["no_result_alert_threshold_seconds"])
        add_shift(self.station.production_line, "08:00", "17:00", days=range(1, 8))
        self.line_head = account("line", "line@example.test", "LINE_HEAD", [self.station.production_line])
        self.maintenance = account("maint", "maint@example.test", "MAINTENANCE", [self.station.production_line])
        self.manager = account("hod", "hod@example.test", "HOD_MANAGER", [self.station.production_line])
        self.production = account("prod", "prod@example.test", "PRODUCTION_HEAD", [self.station.production_line])
        self.plant = account("plant", "plant@example.test", "PLANT_HEAD", [self.station.production_line])

    def set_time(self, minutes):
        make_event(self.station, NOW - timedelta(minutes=minutes))

    def test_email_thresholds_are_read_from_active_django_settings(self):
        self.assertEqual(
            _station_levels(),
            ((1, 900), (2, 1800), (3, 2700), (4, 3600)),
        )


    def test_no_email_before_first_15_minute_escalation(self):
        self.set_time(14)
        self.assertEqual(dispatch_station_idle_emails(now=NOW)["deliveries"], 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_15_30_45_60_minute_escalations_resolve_scope_recipients(self):
        self.set_time(65)
        result = dispatch_station_idle_emails(now=NOW)
        self.assertEqual(result["deliveries"], 5)
        self.assertEqual(
            {item.to[0] for item in mail.outbox},
            {
                "line@example.test", "maint@example.test",
                "hod@example.test", "prod@example.test", "plant@example.test",
            },
        )
        episode = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        self.assertEqual(episode.last_escalation_level, 4)
        self.assertEqual(StationIdleEmailLog.objects.filter(episode=episode, delivery_status="SENT").count(), 5)
        dispatch_station_idle_emails(now=NOW + timedelta(seconds=30))
        self.assertEqual(len(mail.outbox), 5)

    def test_maintenance_closes_current_email_episode(self):
        self.set_time(40)
        self.station.maintenance_started_at = NOW - timedelta(minutes=10)
        self.station.maintenance_until = NOW + timedelta(minutes=10)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])
        dispatch_station_idle_emails(now=NOW)
        self.assertFalse(StationIdleEpisode.objects.filter(status="ACTIVE").exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_recovery_closes_episode(self):
        self.set_time(20)
        dispatch_station_idle_emails(now=NOW)
        make_event(self.station, NOW - timedelta(seconds=10), result="PASS", plc_code="PLC_02")
        dispatch_station_idle_emails(now=NOW + timedelta(seconds=5))
        self.assertFalse(StationIdleEpisode.objects.filter(status="ACTIVE").exists())

    def test_maintenance_time_is_not_counted_against_escalation(self):
        self.set_time(40)
        self.station.maintenance_started_at = NOW - timedelta(minutes=20)
        self.station.maintenance_until = NOW - timedelta(minutes=10)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])
        result = dispatch_station_idle_emails(now=NOW)
        self.assertEqual(result["deliveries"], 0)
        episode = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        self.assertEqual(episode.idle_started_at, NOW - timedelta(minutes=10))
        dispatch_station_idle_emails(now=NOW + timedelta(minutes=5))
        self.assertEqual(len(mail.outbox), 2)





    def test_missing_first_level_recipients_do_not_block_higher_escalations(self):
        self.line_head.is_active = False
        self.line_head.save(update_fields=["is_active"])
        self.maintenance.is_active = False
        self.maintenance.save(update_fields=["is_active"])
        self.set_time(65)

        result = dispatch_station_idle_emails(now=NOW)
        self.assertEqual(result["deliveries"], 3)
        self.assertEqual(
            {item.to[0] for item in mail.outbox},
            {"hod@example.test", "prod@example.test", "plant@example.test"},
        )
        episode = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        self.assertEqual(episode.last_escalation_level, 4)

    def test_idle_episode_pauses_outside_shift_and_resumes_next_shift(self):
        make_event(self.station, ist(2026, 12, 7, 16, 30))
        dispatch_station_idle_emails(now=ist(2026, 12, 7, 16, 32))
        episode = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        original_start = episode.idle_started_at

        dispatch_station_idle_emails(now=ist(2026, 12, 7, 17, 30))
        episode.refresh_from_db()
        self.assertEqual(episode.status, "ACTIVE")
        self.assertEqual(episode.idle_started_at, original_start)
        self.assertEqual(len(mail.outbox), 0)

        dispatch_station_idle_emails(now=ist(2026, 12, 8, 8, 0))
        episode.refresh_from_db()
        self.assertEqual(episode.last_escalation_level, 1)
        self.assertEqual(len(mail.outbox), 2)

    def test_idle_episode_pauses_during_scheduled_break(self):
        self.station.production_line.shifts.all().delete()
        add_shift(
            self.station.production_line, "08:00", "17:00",
            days=range(1, 8), breaks=[("12:00", "12:30")],
        )
        make_event(self.station, ist(2026, 12, 7, 11, 58))
        dispatch_station_idle_emails(now=ist(2026, 12, 7, 12, 15))
        episode = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        self.assertEqual(episode.idle_started_at, ist(2026, 12, 7, 11, 59, 30))
        self.assertEqual(len(mail.outbox), 0)

        dispatch_station_idle_emails(now=ist(2026, 12, 7, 12, 31))
        episode.refresh_from_db()
        self.assertEqual(episode.status, "ACTIVE")
        self.assertEqual(len(mail.outbox), 0)

        dispatch_station_idle_emails(now=ist(2026, 12, 7, 12, 45))
        episode.refresh_from_db()
        self.assertEqual(episode.last_escalation_level, 1)
        self.assertEqual(len(mail.outbox), 2)

    def test_maintenance_between_monitor_polls_restarts_email_episode_at_end(self):
        make_event(self.station, NOW - timedelta(minutes=40))
        dispatch_station_idle_emails(now=NOW - timedelta(minutes=20))
        old = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        maintenance_start = NOW - timedelta(minutes=15)
        maintenance_end = NOW - timedelta(minutes=10)
        StationMaintenanceInterval.objects.create(
            station=self.station,
            started_at=maintenance_start,
            ended_at=maintenance_end,
        )

        dispatch_station_idle_emails(now=NOW)
        old.refresh_from_db()
        self.assertEqual(old.status, "MAINTENANCE")
        self.assertEqual(old.recovered_at, maintenance_start)
        new_episode = StationIdleEpisode.objects.get(station=self.station, status="ACTIVE")
        self.assertEqual(new_episode.idle_started_at, maintenance_end)
        self.assertEqual(new_episode.last_escalation_level, 0)


@override_settings(
    PLC_DISCONNECTION_EMAIL_ENABLED=True,
    PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS=1800,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="IIoT 4.0 <alerts@example.test>",
)
class PLCDisconnectionEmailTests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01", "PLC_02"))
        add_shift(self.station.production_line, "08:00", "17:00", days=range(1, 8))
        self.plc1, self.plc2 = list(self.station.plcs.order_by("plc_id"))
        self.superuser = account("root", "root@example.test", superuser=True)

    def snapshot(self, plc, status, success, attempt):
        return PLCLiveSnapshot.objects.update_or_create(
            plc=plc,
            defaults={
                "connection_status": status,
                "last_success_at": success,
                "last_attempt_at": attempt,
                "last_error": "timeout" if status == "DISCONNECTED" else "",
            },
        )[0]

    def test_no_alert_before_30_eligible_minutes_and_alert_at_threshold(self):
        self.snapshot(self.plc1, "DISCONNECTED", NOW - timedelta(minutes=29), NOW - timedelta(minutes=29))
        dispatch_plc_connection_emails(now=NOW)
        self.assertEqual(len(mail.outbox), 0)

        episode = PLCConnectionEpisode.objects.get(plc_device=self.plc1)
        episode.eligible_disconnect_seconds = 1800
        episode.save(update_fields=["eligible_disconnect_seconds"])
        dispatch_plc_connection_emails(now=NOW)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["root@example.test"])


    def test_disconnection_timer_pauses_outside_shift_and_resumes_next_shift(self):
        disconnected = ist(2026, 12, 7, 17, 30)
        self.snapshot(self.plc1, "DISCONNECTED", disconnected, disconnected)
        dispatch_plc_connection_emails(now=ist(2026, 12, 7, 18, 0))
        episode = PLCConnectionEpisode.objects.get(plc_device=self.plc1)
        self.assertEqual(episode.eligible_disconnect_seconds, 0)
        self.assertEqual(len(mail.outbox), 0)

        dispatch_plc_connection_emails(now=ist(2026, 12, 8, 8, 15))
        episode.refresh_from_db()
        self.assertEqual(episode.eligible_disconnect_seconds, 900)
        self.assertEqual(len(mail.outbox), 0)

        dispatch_plc_connection_emails(now=ist(2026, 12, 8, 8, 30))
        episode.refresh_from_db()
        self.assertEqual(episode.eligible_disconnect_seconds, 1800)
        self.assertEqual(episode.status, "ALERT_SENT")
        self.assertEqual(len(mail.outbox), 1)


    def test_disconnection_timer_excludes_scheduled_breaks(self):
        self.station.production_line.shifts.all().delete()
        add_shift(
            self.station.production_line, "08:00", "17:00",
            days=range(1, 8), breaks=[("12:00", "12:30")],
        )
        disconnected = ist(2026, 12, 7, 11, 50)
        self.snapshot(self.plc1, "DISCONNECTED", disconnected, disconnected)

        dispatch_plc_connection_emails(now=ist(2026, 12, 7, 12, 10))
        episode = PLCConnectionEpisode.objects.get(plc_device=self.plc1)
        self.assertEqual(episode.eligible_disconnect_seconds, 600)
        self.assertEqual(len(mail.outbox), 0)

        dispatch_plc_connection_emails(now=ist(2026, 12, 7, 12, 40))
        episode.refresh_from_db()
        self.assertEqual(episode.eligible_disconnect_seconds, 1200)
        self.assertEqual(len(mail.outbox), 0)

        dispatch_plc_connection_emails(now=ist(2026, 12, 7, 12, 50))
        episode.refresh_from_db()
        self.assertEqual(episode.eligible_disconnect_seconds, 1800)
        self.assertEqual(len(mail.outbox), 1)


    def test_disconnected_plc_without_a_valid_shift_does_not_accumulate_time(self):
        self.station.production_line.shifts.all().delete()
        self.snapshot(self.plc1, "DISCONNECTED", NOW - timedelta(hours=2), NOW - timedelta(hours=2))
        dispatch_plc_connection_emails(now=NOW)
        episode = PLCConnectionEpisode.objects.get(plc_device=self.plc1)
        self.assertEqual(episode.eligible_disconnect_seconds, 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_two_plcs_have_independent_episodes(self):
        self.snapshot(self.plc1, "DISCONNECTED", NOW - timedelta(minutes=40), NOW - timedelta(minutes=40))
        self.snapshot(self.plc2, "CONNECTED", NOW, NOW)
        dispatch_plc_connection_emails(now=NOW)
        self.assertTrue(PLCConnectionEpisode.objects.filter(plc_device=self.plc1).exists())
        self.assertFalse(PLCConnectionEpisode.objects.filter(plc_device=self.plc2).exists())

    def test_reconnection_closes_episode(self):
        self.snapshot(self.plc1, "DISCONNECTED", NOW - timedelta(minutes=5), NOW - timedelta(minutes=5))
        dispatch_plc_connection_emails(now=NOW)
        self.snapshot(self.plc1, "CONNECTED", NOW, NOW)
        dispatch_plc_connection_emails(now=NOW + timedelta(seconds=5))
        self.assertEqual(PLCConnectionEpisode.objects.get(plc_device=self.plc1).status, "RECOVERED")


class EmailNotificationHistoryAPITests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01",))
        self.plc = self.station.plcs.get(plc_id="PLC_01")
        self.line_user = account(
            "history-line-user", "line-history@example.test",
            "LINE_HEAD", [self.station.production_line],
        )
        self.superuser = account(
            "history-superuser", "root-history@example.test", superuser=True,
        )
        self.idle_episode = StationIdleEpisode.objects.create(
            station=self.station,
            idle_started_at=NOW - timedelta(minutes=20),
        )
        self.idle_log = StationIdleEmailLog.objects.create(
            episode=self.idle_episode,
            escalation_level=1,
            recipient="line-history@example.test",
            delivery_status="SENT",
            sent_at=NOW,
        )
        self.plc_episode = PLCConnectionEpisode.objects.create(
            plc_device=self.plc,
            disconnected_at=NOW - timedelta(minutes=30),
            eligible_disconnect_seconds=1800,
            eligible_checkpoint_at=NOW,
        )
        self.plc_log = PLCConnectionEmailLog.objects.create(
            connection_episode=self.plc_episode,
            recipient="root-history@example.test",
            delivery_status="FAILED",
            error_message="SMTP connection failed",
        )

    def test_line_head_only_sees_records_for_assigned_line_and_not_addresses(self):
        client = APIClient()
        client.force_authenticate(user=self.line_user)
        response = client.get("/api/v1/notifications/email/history/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        self.assertFalse(response.data["recipient_addresses_visible"])
        self.assertTrue(all(item["recipient"] is None for item in response.data["results"]))
        self.assertEqual(
            {item["type"] for item in response.data["results"]},
            {"station_idle", "plc_disconnection"},
        )

    def test_superuser_can_see_delivery_recipient_and_error_details(self):
        client = APIClient()
        client.force_authenticate(user=self.superuser)
        response = client.get("/api/v1/notifications/email/history/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["recipient_addresses_visible"])
        recipients = {item["recipient"] for item in response.data["results"]}
        self.assertEqual(recipients, {
            "line-history@example.test", "root-history@example.test",
        })
        failed = next(item for item in response.data["results"] if item["delivery_status"] == "FAILED")
        self.assertEqual(failed["error_message"], "SMTP connection failed")

    def test_user_without_profile_cannot_read_notification_history(self):
        user = User.objects.create_user("no-profile", password="pw")
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get("/api/v1/notifications/email/history/")
        self.assertEqual(response.status_code, 403)


class EmailDeliveryRetryTests(TestCase):
    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="IIoT 4.0 <alerts@example.test>",
    )
    def test_active_superusers_are_ccd_on_every_outgoing_message(self):
        from core.services.email_delivery import _send

        account("cc-root-1", "root1@example.test", superuser=True)
        account("cc-root-2", "root2@example.test", superuser=True)

        self.assertEqual(
            _send("Subject", "Body", "<p>Body</p>", "manager@example.test"),
            1,
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["manager@example.test"])
        self.assertEqual(
            set(mail.outbox[0].cc),
            {"root1@example.test", "root2@example.test"},
        )

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="IIoT 4.0 <alerts@example.test>",
    )
    def test_superuser_primary_recipient_is_not_duplicated_in_cc(self):
        from core.services.email_delivery import _send

        account("cc-root-1", "root1@example.test", superuser=True)
        account("cc-root-2", "root2@example.test", superuser=True)

        self.assertEqual(_send("Subject", "Body", None, "root1@example.test"), 1)
        self.assertEqual(mail.outbox[0].to, ["root1@example.test"])
        self.assertEqual(mail.outbox[0].cc, ["root2@example.test"])

    def test_smtp_failure_is_persisted_and_retried_after_backoff(self):
        station = make_station(plcs=("PLC_01",))
        episode = StationIdleEpisode.objects.create(
            station=station,
            idle_started_at=NOW - timedelta(minutes=20),
        )
        log = StationIdleEmailLog.objects.create(
            episode=episode,
            escalation_level=1,
            recipient="retry@example.test",
            next_retry_at=NOW,
        )
        with patch(
            "core.services.email_delivery._send",
            side_effect=[OSError("SMTP unavailable"), 1],
        ) as send:
            self.assertFalse(deliver_locked_log(
                StationIdleEmailLog, log.pk, "Subject", "Body", "<p>Body</p>", now=NOW,
            ))
            log.refresh_from_db()
            self.assertEqual(log.delivery_status, "FAILED")
            self.assertEqual(log.attempt_count, 1)
            self.assertEqual(log.next_retry_at, NOW + timedelta(minutes=1))

            self.assertFalse(deliver_locked_log(
                StationIdleEmailLog, log.pk, "Subject", "Body", "<p>Body</p>",
                now=NOW + timedelta(seconds=30),
            ))
            self.assertEqual(send.call_count, 1)

            self.assertTrue(deliver_locked_log(
                StationIdleEmailLog, log.pk, "Subject", "Body", "<p>Body</p>",
                now=NOW + timedelta(minutes=1),
            ))
            log.refresh_from_db()
            self.assertEqual(log.delivery_status, "SENT")
            self.assertEqual(log.attempt_count, 2)
            self.assertEqual(send.call_count, 2)
