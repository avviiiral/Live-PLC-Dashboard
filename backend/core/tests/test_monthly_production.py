
from django.contrib.auth.models import User
from rest_framework.test import APIClient, APITestCase

from core.tests.factories import add_shift, ist, make_station


class MonthlyProductionTargetTests(APITestCase):
    def setUp(self):
        admin = User.objects.create_superuser("monthly-root", "monthly-root@example.com", "pw")
        self.client = APIClient()
        self.client.force_authenticate(admin)

    def get_monthly(self, station, month="2026-12"):
        response = self.client.get(
            "/api/v1/dashboard/monthly-production/",
            {"station_id": station.pk, "month": month},
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_target_uses_station_hourly_capacity_times_net_shift_hours(self):
        station = make_station(ideal=12)
        add_shift(
            station.production_line, "08:00", "17:00", days=range(1, 8),
            breaks=(("12:00", "13:00"),),
        )
        data = self.get_monthly(station)
        self.assertEqual(data["target"]["status"], "available")
        self.assertEqual(data["target"]["station_count"], 1)
        self.assertAlmostEqual(data["target"]["stations"][0]["target_per_hour"], 300.0)
        station_target = data["target"]["stations"][0]
        # Monthly target is accumulated only through the current instant.
        # The final day can therefore contribute a partial shift.
        self.assertGreater(float(station_target["net_shift_hours"]), 0.0)
        self.assertAlmostEqual(
            float(data["target"]["target"]),
            float(station_target["target_per_hour"]) * float(station_target["net_shift_hours"]),
            places=1,
        )

    def test_target_is_unavailable_when_cycle_time_is_missing(self):
        station = make_station(ideal=None)
        add_shift(station.production_line, "08:00", "16:00", days=range(1, 8))
        data = self.get_monthly(station)
        self.assertEqual(data["target"]["status"], "not_configured")
        self.assertIsNone(data["target"]["target"])
        self.assertEqual(data["target"]["missing_station_count"], 1)

    def test_target_counts_station_once_even_with_multiple_plcs(self):
        station = make_station(ideal=12, plcs=("PLC_01", "PLC_02"))
        add_shift(station.production_line, "08:00", "16:00", days=range(1, 8))
        data = self.get_monthly(station)
        self.assertEqual(data["target"]["station_count"], 1)
        self.assertEqual(len(data["target"]["stations"]), 1)
        station_target = data["target"]["stations"][0]
        self.assertAlmostEqual(float(station_target["target_per_hour"]), 300.0)
        # net_shift_hours is rounded to 3 decimal places by the API. At
        # 300 units/hour this can introduce up to 0.15 units of difference.
        # The station is counted once regardless of its PLC count.
        self.assertAlmostEqual(
            float(data["target"]["target"]),
            300.0 * float(station_target["net_shift_hours"]),
            delta=0.15,
        )
