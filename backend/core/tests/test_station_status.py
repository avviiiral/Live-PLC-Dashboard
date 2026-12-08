from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils.dateparse import parse_datetime
from django.contrib.auth import get_user_model

from core.models import PLCLiveSnapshot, StationStatusNotification, WebPushSubscription
from core.services.analytics import Scope
from core.services.production_inactivity import (
    dispatch_due_station_status_notifications, production_inactivity_data,
)
from core.tests.factories import ist, make_event, make_station
from rest_framework.test import APIClient


class StationStatusTests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01", "PLC_02"))
        self.now = ist(2026, 12, 7, 12, 0)

    def data(self, station=None, now=None):
        return production_inactivity_data(Scope(station=station or self.station), now=now or self.now)

    def test_station_is_no_data_without_any_production_result(self):
        [status] = self.data()["statuses"]
        self.assertEqual(status["status"], "no_data")
        self.assertIsNone(status["elapsed_seconds"])
        self.assertEqual(status["next_notification_at"], None)

    def test_60_seconds_is_live_and_more_than_60_is_idle(self):
        make_event(self.station, self.now - timedelta(seconds=61), result="FAIL", plc_code="PLC_02")
        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "idle")
        self.assertGreater(status["elapsed_seconds"], 60)
        self.assertEqual(status["last_result"], "FAIL")

        make_event(self.station, self.now - timedelta(seconds=60), result="PASS", plc_code="PLC_01")
        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "live")
        self.assertEqual(status["elapsed_seconds"], 60)
        self.assertEqual(status["last_result"], "PASS")

    def test_latest_result_from_any_plc_keeps_station_live(self):
        make_event(self.station, self.now - timedelta(minutes=8), result="FAIL", plc_code="PLC_01")
        make_event(self.station, self.now - timedelta(seconds=20), result="PASS", plc_code="PLC_02")
        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "live")
        self.assertEqual(status["last_result"], "PASS")
        self.assertEqual(status["elapsed_seconds"], 20)

    def test_idle_duration_is_measured_from_the_last_result_not_from_60_seconds(self):
        last_result = self.now - timedelta(seconds=95)
        make_event(self.station, last_result, result="PASS")
        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "idle")
        self.assertEqual(status["elapsed_seconds"], 95)

    def test_notification_due_times_are_2_minutes_then_every_2_minutes(self):
        last_result = self.now - timedelta(seconds=125)
        make_event(self.station, last_result, result="PASS")
        status = self.data()["statuses"][0]
        self.assertEqual(parse_datetime(status["next_notification_at"]), last_result + timedelta(seconds=240))
        first_due = last_result + timedelta(seconds=120)
        self.assertLessEqual(first_due, self.now)

    def test_maintenance_suppresses_idle_status_and_exposes_expiry(self):
        last_result = self.now - timedelta(minutes=20)
        make_event(self.station, last_result, result="PASS")
        self.station.maintenance_started_at = self.now - timedelta(minutes=5)
        self.station.maintenance_until = self.now + timedelta(minutes=10)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])

        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "maintenance")
        self.assertIsNone(status["elapsed_seconds"])
        self.assertIsNone(status["next_notification_at"])
        self.assertEqual(parse_datetime(status["maintenance_until"]), self.station.maintenance_until)

    def test_idle_clock_excludes_completed_maintenance_window(self):
        last_result = self.now - timedelta(minutes=20)
        make_event(self.station, last_result, result="PASS")
        self.station.maintenance_started_at = self.now - timedelta(minutes=15)
        self.station.maintenance_until = self.now - timedelta(minutes=5)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])

        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "idle")
        self.assertEqual(status["elapsed_seconds"], 600)

    def test_plc_connection_state_is_reported_separately(self):
        make_event(self.station, self.now - timedelta(seconds=20), result="PASS")
        plcs = list(self.station.plcs.order_by("plc_id"))
        PLCLiveSnapshot.objects.create(plc=plcs[0], connection_status="CONNECTED", last_success_at=self.now)
        PLCLiveSnapshot.objects.create(plc=plcs[1], connection_status="DISCONNECTED", last_success_at=self.now)
        status = self.data()["statuses"][0]
        self.assertEqual(status["status"], "live")
        self.assertEqual(status["connection_status"], "connected")


@override_settings(
    STATION_STATUS_LIVE_SECONDS=60,
    STATION_STATUS_FIRST_ALERT_SECONDS=120,
    STATION_STATUS_REPEAT_ALERT_SECONDS=120,
    WEB_PUSH_VAPID_PUBLIC_KEY="public-test",
    WEB_PUSH_VAPID_PRIVATE_KEY="private-test",
    WEB_PUSH_VAPID_CLAIMS_EMAIL="mailto:test@example.com",
)
class StationPushDispatcherTests(TestCase):
    def setUp(self):
        self.station = make_station()
        self.now = ist(2026, 12, 7, 12, 0)
        self.user = get_user_model().objects.create_user("push-user", password="pw")
        self.subscription = WebPushSubscription.objects.create(
            user=self.user, endpoint="https://push.example.test/endpoint",
            p256dh="p256dh", auth="auth",
        )

    @patch("core.services.production_inactivity._send_web_push")
    def test_first_notification_is_sent_at_two_minutes(self, send):
        last = self.now - timedelta(seconds=120)
        make_event(self.station, last)
        with patch("core.services.production_inactivity.timezone.now", return_value=self.now):
            result = dispatch_due_station_status_notifications(now=self.now)
        self.assertEqual(result["deliveries"], 1)
        send.assert_called_once()
        checkpoint = StationStatusNotification.objects.get(station=self.station)
        self.assertEqual(checkpoint.notification_number, 1)
        self.assertEqual(checkpoint.next_due_at, last + timedelta(seconds=240))

    @patch("core.services.production_inactivity._send_web_push")
    def test_active_maintenance_suppresses_push_and_checkpoint_creation(self, send):
        last = self.now - timedelta(minutes=5)
        make_event(self.station, last)
        self.station.maintenance_started_at = self.now - timedelta(minutes=2)
        self.station.maintenance_until = self.now + timedelta(minutes=13)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])

        result = dispatch_due_station_status_notifications(now=self.now)

        self.assertEqual(result["deliveries"], 0)
        send.assert_not_called()
        self.assertFalse(StationStatusNotification.objects.filter(station=self.station).exists())

    @patch("core.services.production_inactivity._send_web_push")
    def test_notification_clock_resumes_after_completed_maintenance(self, send):
        last = self.now - timedelta(minutes=20)
        make_event(self.station, last)
        self.station.maintenance_started_at = self.now - timedelta(minutes=15)
        self.station.maintenance_until = self.now - timedelta(minutes=5)
        self.station.save(update_fields=["maintenance_started_at", "maintenance_until"])

        result = dispatch_due_station_status_notifications(now=self.now)

        self.assertEqual(result["deliveries"], 1)
        send.assert_called_once()
        checkpoint = StationStatusNotification.objects.get(station=self.station)
        self.assertEqual(checkpoint.next_due_at, last + timedelta(minutes=14))

    @patch("core.services.production_inactivity._send_web_push")
    def test_new_result_resets_episode_and_stops_old_repeat_notifications(self, send):
        last = self.now - timedelta(minutes=6)
        make_event(self.station, last)
        dispatch_due_station_status_notifications(now=self.now)
        self.assertEqual(send.call_count, 1)
        make_event(self.station, self.now - timedelta(seconds=10), result="PASS")
        send.reset_mock()
        dispatch_due_station_status_notifications(now=self.now + timedelta(seconds=5))
        send.assert_not_called()
        self.assertFalse(StationStatusNotification.objects.filter(station=self.station).exists())


class StationMaintenanceApiTests(TestCase):
    def setUp(self):
        self.station = make_station()
        self.user = get_user_model().objects.create_user("maintenance-user", password="pw")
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
