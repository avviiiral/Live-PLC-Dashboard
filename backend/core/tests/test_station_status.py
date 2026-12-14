from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient, APITestCase

from core.models import PLCLiveSnapshot, Role, StationStatusNotification, UserProfile, WebPushSubscription
from core.services.analytics import Scope
from core.services.production_inactivity import (
    dispatch_due_station_status_notifications, production_inactivity_data,
)
from core.tests.factories import add_shift, ist, make_event, make_station, set_line_cycle_time

# 2026-12-07 is a Monday. Tests use an explicit 2-minute station idle timeout.
NOW = ist(2026, 12, 7, 12, 0)


def configure(station, cycle_time=45, breaks=()):
    """Give the station's line a cycle time and a 08:00-17:00 shift on every day."""
    set_line_cycle_time(station, cycle_time)
    station.no_result_alert_threshold_seconds = 120
    station.save(update_fields=["no_result_alert_threshold_seconds"])
    return add_shift(station.production_line, "08:00", "17:00", name="Day", breaks=breaks)


class StationStatusTests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01", "PLC_02"))
        configure(self.station)

    def data(self, now=NOW, station=None):
        return production_inactivity_data(Scope(station=station or self.station), now=now)

    def status(self, now=NOW):
        return self.data(now)["statuses"][0]

    def test_station_is_no_data_without_any_production_result(self):
        status = self.status()
        self.assertEqual(status["status"], "no_data")
        self.assertIsNone(status["elapsed_seconds"])
        self.assertIsNone(status["next_notification_at"])

    def test_missing_cycle_time_does_not_disable_a_configured_idle_timeout(self):
        set_line_cycle_time(self.station, None)
        make_event(self.station, NOW - timedelta(minutes=10))
        status = self.status()
        self.assertEqual(status["status"], "idle")
        self.assertTrue(status["monitoring_enabled"])
        self.assertEqual(status["idle_threshold_seconds"], 120)
        self.assertNotIn("Ideal cycle time is not configured.", status["configuration_issues"])

    def test_missing_idle_timeout_means_monitoring_is_not_configured(self):
        self.station.no_result_alert_threshold_seconds = None
        self.station.save(update_fields=["no_result_alert_threshold_seconds"])
        make_event(self.station, NOW - timedelta(minutes=10))
        status = self.status()
        self.assertEqual(status["status"], "not_configured")
        self.assertFalse(status["monitoring_enabled"])
        self.assertIsNone(status["idle_threshold_seconds"])
        self.assertIn("Idle timeout is not configured.", status["configuration_issues"])

    def test_no_enabled_shift_means_schedule_not_configured(self):
        self.station.production_line.shifts.update(is_enabled=False)
        make_event(self.station, NOW - timedelta(minutes=10))
        status = self.status()
        self.assertEqual(status["status"], "not_configured")
        self.assertIn("No enabled shift is configured.", status["configuration_issues"])

    def test_live_below_threshold_and_idle_at_threshold(self):
        make_event(self.station, NOW - timedelta(seconds=119), result="FAIL", plc_code="PLC_02")
        status = self.status()
        self.assertEqual((status["status"], status["active_idle_seconds"]), ("live", 119))
        self.assertEqual(status["last_result"], "FAIL")

        self.assertEqual(self.status(NOW + timedelta(seconds=1))["status"], "idle")
        alert = self.data(NOW + timedelta(seconds=1))["alerts"][0]
        self.assertEqual(alert["active_idle_seconds"], 120)
        self.assertEqual(alert["elapsed_seconds"], 120)

    def test_current_shift_idle_counts_completed_gaps_only(self):
        make_event(self.station, ist(2026, 12, 7, 8, 0))
        make_event(self.station, ist(2026, 12, 7, 8, 10), plc_code="PLC_02")
        status = self.status(ist(2026, 12, 7, 8, 11))
        self.assertEqual(status["current_shift_idle_seconds"], 480)
        self.assertEqual(status["current_shift_scheduled_seconds"], 660)
        self.assertEqual(status["current_shift_idle_percent"], 72.73)

    def test_idle_threshold_crossing_uses_each_gap_not_total_shift_gap(self):
        make_event(self.station, ist(2026, 12, 7, 8, 0))
        make_event(self.station, ist(2026, 12, 7, 8, 2, 30))
        make_event(self.station, ist(2026, 12, 7, 8, 5))
        status = self.status(ist(2026, 12, 7, 8, 10))
        # Two separate 2m30s gaps each contribute 30 seconds over the threshold.
        self.assertEqual(status["current_shift_idle_seconds"], 60)

    def test_current_shift_idle_excludes_breaks(self):
        self.station.production_line.shifts.all().delete()
        configure(self.station, breaks=[("08:03", "08:05")])
        make_event(self.station, ist(2026, 12, 7, 8, 0))
        make_event(self.station, ist(2026, 12, 7, 8, 9), plc_code="PLC_02")
        status = self.status(ist(2026, 12, 7, 8, 10))
        # 7 eligible minutes between results minus the 2-minute threshold.
        self.assertEqual(status["current_shift_idle_seconds"], 300)
        self.assertEqual(status["current_shift_scheduled_seconds"], 480)

    def test_shift_kpi_threshold_can_span_across_a_break(self):
        self.station.production_line.shifts.all().delete()
        configure(self.station, breaks=[("08:01", "08:04")])
        make_event(self.station, ist(2026, 12, 7, 8, 0))
        make_event(self.station, ist(2026, 12, 7, 8, 9), plc_code="PLC_02")
        status = self.status(ist(2026, 12, 7, 8, 10))
        # 6 eligible minutes span the break; subtract the 2-minute threshold.
        self.assertEqual(status["current_shift_idle_seconds"], 240)

    def test_shift_kpi_does_not_count_idle_before_first_shift_result(self):
        status = self.status(ist(2026, 12, 7, 8, 10))
        self.assertEqual(status["current_shift_idle_seconds"], 0)
        self.assertEqual(status["current_shift_scheduled_seconds"], 600)

    def test_current_shift_idle_resets_at_new_shift_boundary(self):
        self.station.production_line.shifts.all().delete()
        add_shift(self.station.production_line, "06:00", "14:00", name="Morning")
        add_shift(self.station.production_line, "14:00", "22:00", name="Evening")
        make_event(self.station, ist(2026, 12, 7, 13, 55))
        status = self.status(ist(2026, 12, 7, 14, 5))
        self.assertEqual(status["current_shift_idle_seconds"], 0)
        self.assertEqual(status["current_shift_scheduled_seconds"], 300)

    def test_configured_idle_timeout_is_independent_of_effective_cycle_time(self):
        self.station.cycle_time_mode, self.station.ideal_cycle_time_seconds = "CUSTOM", 90
        self.station.no_result_alert_threshold_seconds = 210
        self.station.save(update_fields=[
            "cycle_time_mode", "ideal_cycle_time_seconds", "no_result_alert_threshold_seconds",
        ])
        make_event(self.station, NOW - timedelta(seconds=200))
        status = self.status()
        self.assertEqual((status["status"], status["idle_threshold_seconds"]), ("live", 210))
        self.assertEqual(status["effective_cycle_time_seconds"], 90)
        self.assertEqual(status["idle_timeout_minutes"], 3.5)
        self.assertEqual(self.status(NOW + timedelta(seconds=10))["status"], "idle")

    def test_latest_result_from_any_plc_resets_the_station_clock(self):
        make_event(self.station, NOW - timedelta(minutes=8), result="FAIL", plc_code="PLC_01")
        make_event(self.station, NOW - timedelta(seconds=20), result="PASS", plc_code="PLC_02")
        status = self.status()
        self.assertEqual(status["status"], "live")
        self.assertEqual(status["last_result"], "PASS")
        self.assertEqual(status["active_idle_seconds"], 20)

    def test_unclassified_events_do_not_reset_the_clock(self):
        make_event(self.station, NOW - timedelta(minutes=5), result="PASS")
        make_event(self.station, NOW - timedelta(seconds=5), result="UNKNOWN")
        status = self.status()
        self.assertEqual((status["status"], status["active_idle_seconds"]), ("idle", 300))

    def test_break_pauses_the_idle_clock(self):
        # Spec example: last result 12:00, break 12:01-12:30, IDLE at 12:31.
        self.station.production_line.shifts.all().delete()
        configure(self.station, breaks=[("12:01", "12:30")])
        make_event(self.station, NOW)
        status = self.status(NOW + timedelta(seconds=30))
        self.assertEqual(parse_datetime(status["next_notification_at"]), ist(2026, 12, 7, 12, 31))
        on_break = self.status(ist(2026, 12, 7, 12, 15))
        self.assertEqual((on_break["status"], on_break["active_idle_seconds"]), ("on_break", 60))
        self.assertEqual(on_break["current_break"]["name"], "Break 1")
        self.assertEqual(self.status(ist(2026, 12, 7, 12, 30, 59))["status"], "live")
        idle = self.status(ist(2026, 12, 7, 12, 31))
        self.assertEqual((idle["status"], idle["active_idle_seconds"]), ("idle", 120))

    def test_outside_shift_is_not_idle(self):
        make_event(self.station, ist(2026, 12, 7, 16, 58))
        status = self.status(ist(2026, 12, 7, 18, 0))
        self.assertEqual((status["status"], status["active_idle_seconds"]), ("outside_shift", 120))
        self.assertIsNone(status["current_shift"])
        self.assertEqual(self.data(ist(2026, 12, 7, 18, 0))["alerts"], [])
        self.assertEqual(self.status(ist(2026, 12, 8, 8, 0, 1))["status"], "idle")

    def test_maintenance_suppresses_idle_status_and_exposes_expiry(self):
        make_event(self.station, NOW - timedelta(minutes=20))
        self.station.maintenance_started_at = NOW - timedelta(minutes=5)
        self.station.maintenance_until = NOW + timedelta(minutes=10)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])

        status = self.status()
        self.assertEqual(status["status"], "maintenance")
        self.assertIsNone(status["elapsed_seconds"])
        self.assertIsNone(status["next_notification_at"])
        self.assertEqual(parse_datetime(status["maintenance_until"]), self.station.maintenance_until)

    def test_idle_clock_excludes_completed_maintenance_window(self):
        make_event(self.station, NOW - timedelta(minutes=20))
        self.station.maintenance_started_at = NOW - timedelta(minutes=15)
        self.station.maintenance_until = NOW - timedelta(minutes=5)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])

        status = self.status()
        self.assertEqual(status["status"], "idle")
        self.assertEqual(status["active_idle_seconds"], 600)

    def test_next_notification_is_due_every_120_eligible_seconds(self):
        make_event(self.station, NOW - timedelta(seconds=125))
        status = self.status()
        self.assertEqual(parse_datetime(status["next_notification_at"]), NOW + timedelta(seconds=115))

    def test_status_exposes_effective_configuration(self):
        make_event(self.station, NOW - timedelta(seconds=10))
        status = self.status()
        self.assertEqual(status["effective_cycle_time_seconds"], 45)
        self.assertEqual(status["idle_timeout_minutes"], 2)
        self.assertEqual(status["idle_threshold_seconds"], 120)
        self.assertEqual((status["schedule_mode"], status["effective_schedule_source"]), ("INHERIT", "line"))
        self.assertEqual(status["current_shift"], {"name": "Day", "start_time": "08:00", "end_time": "17:00"})
        self.assertTrue(status["monitoring_enabled"])

    def test_plc_connection_state_is_reported_separately(self):
        make_event(self.station, NOW - timedelta(seconds=20))
        plcs = list(self.station.plcs.order_by("plc_id"))
        PLCLiveSnapshot.objects.create(plc=plcs[0], connection_status="CONNECTED", last_success_at=NOW)
        PLCLiveSnapshot.objects.create(plc=plcs[1], connection_status="DISCONNECTED", last_success_at=NOW)
        status = self.status()
        self.assertEqual(status["status"], "live")
        self.assertEqual(status["connection_status"], "connected")

    def test_query_count_does_not_grow_with_stations(self):
        make_event(self.station, NOW - timedelta(seconds=20))
        line = self.station.production_line

        def add_custom_station(name):
            other = make_station(station_name=name, plcs=("PLC_01",), ip_prefix="198.51.100.")
            add_shift(other, "06:00", "18:00", breaks=[("12:00", "12:30")])
            other.schedule_mode = "CUSTOM"
            other.save(update_fields=["schedule_mode"])
            make_event(other, NOW - timedelta(seconds=40))

        add_custom_station("Station B")
        with CaptureQueriesContext(connection) as two_stations:
            production_inactivity_data(Scope(line=line), now=NOW)
        add_custom_station("Station C")
        add_custom_station("Station D")
        with CaptureQueriesContext(connection) as four_stations:
            statuses = production_inactivity_data(Scope(line=line), now=NOW)["statuses"]
        self.assertEqual(len(statuses), 4)
        self.assertEqual(len(four_stations), len(two_stations))


@override_settings(
    WEB_PUSH_VAPID_PUBLIC_KEY="public-test",
    WEB_PUSH_VAPID_PRIVATE_KEY="private-test",
    WEB_PUSH_VAPID_CLAIMS_EMAIL="mailto:test@example.com",
)
@patch("core.services.production_inactivity._send_web_push")
class StationPushDispatcherTests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01", "PLC_02"))
        self.shift = configure(self.station)
        self.user = User.objects.create_user("push-user", password="pw")
        role, _ = Role.objects.get_or_create(code="HOD_MANAGER", defaults={"name": "HOD / Manager"})
        profile = UserProfile.objects.create(user=self.user, role=role)
        profile.assigned_lines.set([self.station.production_line])
        self.subscription = WebPushSubscription.objects.create(
            user=self.user, endpoint="https://push.example.test/endpoint",
            p256dh="p256dh", auth="auth",
        )

    def dispatch(self, now):
        return dispatch_due_station_status_notifications(now=now)

    def checkpoint(self):
        return StationStatusNotification.objects.get(station=self.station)

    def test_push_notifications_are_isolated_by_assigned_production_line(self, send):
        other_station = make_station(
            plant_name=self.station.production_line.plant.name,
            line_name="Separate Line",
            station_name="Separate Line Station",
            ip_prefix="198.51.100.",
        )
        configure(other_station)
        make_event(self.station, NOW - timedelta(seconds=150))
        make_event(other_station, NOW - timedelta(seconds=150))

        other_user = User.objects.create_user("other-line-reader", password="pw")
        role, _ = Role.objects.get_or_create(code="LINE_HEAD", defaults={"name": "Line Head"})
        other_profile = UserProfile.objects.create(user=other_user, role=role)
        other_profile.assigned_lines.set([other_station.production_line])
        other_subscription = WebPushSubscription.objects.create(
            user=other_user, endpoint="https://push.example.test/other-line",
            p256dh="p256dh", auth="auth",
        )

        unassigned_user = User.objects.create_user("unassigned-reader", password="pw")
        WebPushSubscription.objects.create(
            user=unassigned_user, endpoint="https://push.example.test/unassigned",
            p256dh="p256dh", auth="auth",
        )

        result = self.dispatch(NOW)
        self.assertEqual(result["deliveries"], 2)
        deliveries = {
            (call.args[0].user_id, call.args[1]["station_id"])
            for call in send.call_args_list
        }
        self.assertEqual(deliveries, {
            (self.user.pk, self.station.pk),
            (other_user.pk, other_station.pk),
        })
        self.assertNotIn((self.user.pk, other_station.pk), deliveries)
        self.assertNotIn((other_user.pk, self.station.pk), deliveries)
        self.assertNotIn((unassigned_user.pk, self.station.pk), deliveries)
        self.assertNotIn((unassigned_user.pk, other_station.pk), deliveries)
        self.assertIsNotNone(other_subscription.pk)

    def test_first_notification_is_sent_at_the_exact_threshold(self, send):
        last = NOW - timedelta(seconds=120)
        make_event(self.station, last)
        self.assertEqual(self.dispatch(NOW - timedelta(seconds=1))["deliveries"], 0)
        self.assertFalse(StationStatusNotification.objects.exists())

        result = self.dispatch(NOW)
        self.assertEqual((result["deliveries"], result["due_episodes"]), (1, 1))
        send.assert_called_once()
        self.assertIn("120 s of scheduled production time", send.call_args.args[1]["body"])
        checkpoint = self.checkpoint()
        self.assertEqual(checkpoint.notification_number, 1)
        self.assertEqual(checkpoint.next_due_at, last + timedelta(seconds=240))

    def test_repeats_after_120_additional_eligible_seconds(self, send):
        make_event(self.station, NOW - timedelta(seconds=120))
        self.dispatch(NOW)
        self.dispatch(NOW + timedelta(seconds=119))
        self.assertEqual(send.call_count, 1)
        self.dispatch(NOW + timedelta(seconds=120))
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.checkpoint().notification_number, 2)

    def test_repeated_scheduler_runs_do_not_duplicate_notifications(self, send):
        make_event(self.station, NOW - timedelta(seconds=150))
        for _ in range(3):
            self.dispatch(NOW)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(StationStatusNotification.objects.count(), 1)

    def test_no_notification_during_a_break(self, send):
        self.shift.delete()
        configure(self.station, breaks=[("12:01", "12:30")])
        make_event(self.station, NOW)
        self.dispatch(ist(2026, 12, 7, 12, 20))
        send.assert_not_called()
        self.dispatch(ist(2026, 12, 7, 12, 31))
        send.assert_called_once()

    def test_no_notification_outside_shifts(self, send):
        make_event(self.station, ist(2026, 12, 7, 16, 58))
        self.dispatch(ist(2026, 12, 7, 17, 30))
        send.assert_not_called()
        self.dispatch(ist(2026, 12, 8, 8, 0, 5))
        send.assert_called_once()
        self.assertEqual(self.checkpoint().notification_number, 1)

    def test_active_maintenance_suppresses_push_and_checkpoint_creation(self, send):
        make_event(self.station, NOW - timedelta(minutes=5))
        self.station.maintenance_started_at = NOW - timedelta(minutes=2)
        self.station.maintenance_until = NOW + timedelta(minutes=13)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])
        self.assertEqual(self.dispatch(NOW)["deliveries"], 0)
        send.assert_not_called()
        self.assertFalse(StationStatusNotification.objects.filter(station=self.station).exists())

    def test_notification_clock_resumes_after_completed_maintenance(self, send):
        last = NOW - timedelta(minutes=20)
        make_event(self.station, last)
        self.station.maintenance_started_at = NOW - timedelta(minutes=15)
        self.station.maintenance_until = NOW - timedelta(minutes=5)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])
        self.assertEqual(self.dispatch(NOW)["deliveries"], 1)
        # 600 s of idle time reached ladder step 5; missed steps are not sent in a burst.
        checkpoint = self.checkpoint()
        self.assertEqual(checkpoint.notification_number, 5)
        self.assertEqual(checkpoint.next_due_at, NOW + timedelta(seconds=120))

    def test_missing_idle_timeout_or_schedule_sends_nothing(self, send):
        make_event(self.station, NOW - timedelta(minutes=10))
        self.station.no_result_alert_threshold_seconds = None
        self.station.save(update_fields=["no_result_alert_threshold_seconds"])
        self.dispatch(NOW)
        self.station.no_result_alert_threshold_seconds = 120
        self.station.save(update_fields=["no_result_alert_threshold_seconds"])
        self.shift.delete()
        self.dispatch(NOW)
        send.assert_not_called()
        self.assertFalse(StationStatusNotification.objects.exists())

    def test_new_pass_or_fail_ends_the_old_episode(self, send):
        make_event(self.station, NOW - timedelta(minutes=6))
        self.dispatch(NOW)
        self.assertEqual(send.call_count, 1)
        make_event(self.station, NOW - timedelta(seconds=10), result="FAIL", plc_code="PLC_02")
        send.reset_mock()
        self.dispatch(NOW + timedelta(seconds=5))
        send.assert_not_called()
        self.assertFalse(StationStatusNotification.objects.filter(station=self.station).exists())

    def test_schedule_and_cycle_time_changes_recalculate_the_pending_due_time(self, send):
        make_event(self.station, NOW - timedelta(seconds=120))
        self.dispatch(NOW)
        self.assertEqual(self.checkpoint().next_due_at, NOW + timedelta(seconds=120))

        self.shift.delete()
        configure(self.station, breaks=[("12:01", "12:10")])
        self.dispatch(NOW + timedelta(seconds=30))
        self.assertEqual(self.checkpoint().next_due_at, NOW + timedelta(minutes=10, seconds=60))

        # Change the user-configured timeout; cycle time no longer drives IDLE.
        self.station.no_result_alert_threshold_seconds = 210
        self.station.save(update_fields=["no_result_alert_threshold_seconds"])
        self.dispatch(NOW + timedelta(seconds=40))
        self.assertEqual(self.checkpoint().next_due_at, NOW + timedelta(minutes=10, seconds=150))
        self.assertEqual(send.call_count, 1)

    def test_deactivated_station_episode_is_removed(self, send):
        make_event(self.station, NOW - timedelta(seconds=150))
        self.dispatch(NOW)
        self.station.is_active = False
        self.station.save(update_fields=["is_active"])
        self.dispatch(NOW + timedelta(minutes=5))
        self.assertFalse(StationStatusNotification.objects.exists())
        self.assertEqual(send.call_count, 1)

    def test_other_stations_keep_their_episodes_during_maintenance(self, send):
        other = make_station(station_name="Final Testing", ip_prefix="198.51.100.")
        make_event(self.station, NOW - timedelta(seconds=150))
        make_event(other, NOW - timedelta(seconds=150))
        other.maintenance_started_at, other.maintenance_until = NOW - timedelta(minutes=1), NOW + timedelta(minutes=14)
        other.save(update_fields=["maintenance_started_at", "maintenance_until"])
        self.dispatch(NOW)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[1]["station_id"], self.station.pk)


class StationMaintenanceApiTests(APITestCase):
    def setUp(self):
        self.station = make_station()
        self.user = User.objects.create_user("maintenance-user", password="pw")
        role, _ = Role.objects.get_or_create(code="MAINTENANCE", defaults={"name": "Maintenance"})
        profile = UserProfile.objects.create(user=self.user, role=role)
        profile.assigned_lines.set([self.station.production_line])
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.now = ist(2026, 12, 8, 12, 0)

    @patch("core.api.dashboard.timezone.now")
    def test_maintenance_can_be_enabled_for_an_allowed_duration(self, mocked_now):
        mocked_now.return_value = self.now
        response = self.client.post(
            "/api/v1/dashboard/station-maintenance/",
            {"station_id": self.station.pk, "under_maintenance": True, "duration_minutes": 30},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["maintenance_active"])
        self.assertEqual(
            parse_datetime(response.data["maintenance_until"]),
            self.now + timedelta(minutes=30),
        )

    @patch("core.api.dashboard.timezone.now")
    def test_maintenance_can_be_ended_early_and_idle_pause_is_retained(self, mocked_now):
        start = self.now
        mocked_now.return_value = start
        self.client.post(
            "/api/v1/dashboard/station-maintenance/",
            {"station_id": self.station.pk, "under_maintenance": True, "duration_minutes": 60},
            format="json",
        )
        end = start + timedelta(minutes=12)
        mocked_now.return_value = end
        response = self.client.post(
            "/api/v1/dashboard/station-maintenance/",
            {"station_id": self.station.pk, "under_maintenance": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["maintenance_active"])
        self.station.refresh_from_db()
        self.assertEqual(self.station.maintenance_started_at, start)
        self.assertEqual(self.station.maintenance_until, end)

    def test_unsupported_duration_is_rejected(self):
        response = self.client.post(
            "/api/v1/dashboard/station-maintenance/",
            {"station_id": self.station.pk, "under_maintenance": True, "duration_minutes": 20},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
