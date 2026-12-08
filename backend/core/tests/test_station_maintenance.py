"""Timestamped station-maintenance records and daily production-availability tests."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import StationMaintenanceInterval
from core.services.production_schedule import daily_production_ideal_time
from core.tests.factories import add_shift, ist, make_station

IST = ZoneInfo("Asia/Kolkata")
MAINTENANCE_URL = "/api/v1/dashboard/station-maintenance/"


class StationMaintenanceApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("maintenance-admin", "maintenance@example.com", "pw")
        self.station = make_station()
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_manual_local_start_time_is_saved_and_closed_when_maintenance_is_disabled(self):
        desired_start = (timezone.now() - timedelta(minutes=75)).astimezone(IST).replace(second=0, microsecond=0)
        entered = desired_start.strftime("%Y-%m-%dT%H:%M")

        response = self.client.post(
            MAINTENANCE_URL,
            {
                "station_id": self.station.pk,
                "under_maintenance": True,
                "maintenance_started_at": entered,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        interval = StationMaintenanceInterval.objects.get(station=self.station)
        expected = timezone.make_aware(datetime.strptime(entered, "%Y-%m-%dT%H:%M"), IST)
        self.assertEqual(interval.started_at, expected)
        self.assertIsNone(interval.ended_at)

        listing = self.client.get(MAINTENANCE_URL)
        self.assertEqual(listing.status_code, 200)
        listed = next(item for item in listing.data["stations"] if item["id"] == self.station.pk)
        self.assertTrue(listed["maintenance_active"])
        self.assertEqual(listed["maintenance_started_at_local"], entered)

        stopped = self.client.post(
            MAINTENANCE_URL,
            {"station_id": self.station.pk, "under_maintenance": False},
            format="json",
        )
        self.assertEqual(stopped.status_code, 200, stopped.data)
        interval.refresh_from_db()
        self.assertIsNotNone(interval.ended_at)
        self.assertGreater(interval.ended_at, interval.started_at)

    def test_future_maintenance_start_is_rejected(self):
        future = (timezone.now() + timedelta(hours=1)).astimezone(IST).strftime("%Y-%m-%dT%H:%M")
        response = self.client.post(
            MAINTENANCE_URL,
            {
                "station_id": self.station.pk,
                "under_maintenance": True,
                "maintenance_started_at": future,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(StationMaintenanceInterval.objects.filter(station=self.station).exists())

    def test_duplicate_open_maintenance_is_rejected(self):
        started = timezone.now() - timedelta(minutes=20)
        StationMaintenanceInterval.objects.create(station=self.station, started_at=started)
        response = self.client.post(
            MAINTENANCE_URL,
            {
                "station_id": self.station.pk,
                "under_maintenance": True,
                "maintenance_started_at": (started - timedelta(minutes=10)).astimezone(IST).strftime("%Y-%m-%dT%H:%M"),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 409)


class DailyProductionIdealTimeTests(TestCase):
    def test_dashboard_summary_returns_daily_ideal_time_for_selected_station(self):
        station = make_station(plant_name="Ideal Time Plant", line_name="Ideal Time Line", station_name="Ideal Time Station", ideal=45)
        add_shift(
            station.production_line,
            "00:00",
            "00:00",
            name="Full day",
        )
        production_date = timezone.now().astimezone(IST).date() - timedelta(days=1)
        started = ist(production_date.year, production_date.month, production_date.day, 2)
        StationMaintenanceInterval.objects.create(
            station=station, started_at=started, ended_at=started + timedelta(hours=1),
        )
        user = get_user_model().objects.create_superuser("summary-admin", "summary@example.com", "pw")
        client = APIClient()
        client.force_authenticate(user)

        response = client.get(
            "/api/v1/dashboard/summary/",
            {
                "station_id": station.pk,
                "date_from": production_date.isoformat(),
                "date_to": production_date.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200, response.data)
        ideal = response.data["ideal"]
        self.assertEqual(ideal["daily_ideal_time_date"], production_date.isoformat())
        self.assertEqual(ideal["daily_production_ideal_time_seconds"], 23 * 3600)
        self.assertEqual(ideal["maintenance_excluded_seconds"], 3600)


    def test_maintenance_is_excluded_and_overlapping_shift_break_is_not_double_counted(self):
        station = make_station(ideal=45)
        add_shift(
            station.production_line,
            "00:00",
            "00:00",
            name="Full day",
            breaks=(("03:00", "03:30"),),
        )
        production_date = timezone.now().astimezone(IST).date() - timedelta(days=1)
        maintenance_started = ist(
            production_date.year, production_date.month, production_date.day, 2,
        )
        StationMaintenanceInterval.objects.create(
            station=station,
            started_at=maintenance_started,
            ended_at=maintenance_started + timedelta(hours=2),
        )

        result = daily_production_ideal_time(station, production_date)

        self.assertEqual(result["scheduled_seconds"], 23.5 * 3600)
        self.assertEqual(result["maintenance_excluded_seconds"], 1.5 * 3600)
        self.assertEqual(result["ideal_seconds"], 22 * 3600)
