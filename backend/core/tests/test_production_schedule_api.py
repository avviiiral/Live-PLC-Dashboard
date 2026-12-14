"""Line default and station override endpoints of the production schedule."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from rest_framework.test import APIClient, APITestCase

from core.models import ProductionShift, ShiftBreak
from core.tests.factories import make_station

DAY_SHIFT = {
    "name": "Shift 1", "start_time": "08:00", "end_time": "17:00", "working_days": [1, 2, 3, 4, 5, 6],
    "is_enabled": True,
    "breaks": [
        {"name": "Lunch", "start_time": "13:00", "end_time": "13:30", "is_enabled": True},
        {"name": "Tea", "start_time": "16:00", "end_time": "16:15", "is_enabled": True},
    ],
}
NIGHT_SHIFT = {"name": "Night", "start_time": "22:00", "end_time": "06:00", "working_days": [1, 2, 3, 4, 5],
               "breaks": [{"name": "Meal", "start_time": "02:00", "end_time": "02:30"}]}


class ScheduleApiTestCase(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("root", "root@example.com", "pw")
        self.operator = User.objects.create_user("operator", password="pw")
        self.station = make_station()
        self.line = self.station.production_line
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.line_url = f"/api/v1/config/lines/{self.line.pk}/production-schedule/"
        self.station_url = f"/api/v1/config/stations/{self.station.pk}/production-schedule/"

    def put_line(self, cycle_time: object = 45, shifts=(DAY_SHIFT,)):  # any JSON value, invalid ones included
        return self.client.put(
            self.line_url, {"default_ideal_cycle_time_seconds": cycle_time, "shifts": list(shifts)}, format="json",
        )

    def put_station(self, **body):
        body = {"cycle_time_mode": "INHERIT", "schedule_mode": "INHERIT", **body}
        return self.client.put(self.station_url, body, format="json")

    def effective(self):
        return self.client.get(self.station_url).data["effective"]


class LineScheduleApiTests(ScheduleApiTestCase):
    def test_unconfigured_line_has_no_defaults(self):
        data = self.client.get(self.line_url).data
        self.assertIsNone(data["default_ideal_cycle_time_seconds"])
        self.assertEqual(data["shifts"], [])
        self.assertEqual(data["timezone"], "Asia/Kolkata")

    def test_line_defaults_are_saved_with_shifts_and_breaks(self):
        response = self.put_line(shifts=[DAY_SHIFT, NIGHT_SHIFT])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["default_ideal_cycle_time_seconds"], 45)
        night, day = response.data["shifts"][1], response.data["shifts"][0]
        self.assertEqual((day["start_time"], day["end_time"]), ("08:00", "17:00"))
        self.assertEqual(day["working_days"], [1, 2, 3, 4, 5, 6])
        self.assertEqual([item["name"] for item in day["breaks"]], ["Lunch", "Tea"])
        self.assertEqual((night["start_time"], night["end_time"]), ("22:00", "06:00"))
        self.assertEqual(self.client.get(self.line_url).data["shifts"], response.data["shifts"])

    def test_put_replaces_and_deletes_shifts_and_breaks(self):
        self.put_line(shifts=[DAY_SHIFT, NIGHT_SHIFT])
        edited = {**DAY_SHIFT, "end_time": "16:00", "breaks": [DAY_SHIFT["breaks"][0]]}
        self.assertEqual(self.put_line(shifts=[edited]).status_code, 200)
        self.assertEqual(ProductionShift.objects.filter(production_line=self.line).count(), 1)
        self.assertEqual(ShiftBreak.objects.count(), 1)

    def test_invalid_cycle_time_is_rejected(self):
        for value in (0, -3, "abc", True, "NaN"):
            with self.subTest(value=value):
                response = self.put_line(cycle_time=value)
                self.assertEqual(response.status_code, 400)
                self.assertIn("default_ideal_cycle_time_seconds", response.data["detail"])

    def test_invalid_schedule_is_rejected_without_partial_changes(self):
        self.put_line(cycle_time=45)
        overlapping = {**NIGHT_SHIFT, "start_time": "16:00", "working_days": [1]}
        response = self.put_line(cycle_time=60, shifts=[DAY_SHIFT, overlapping])
        self.assertEqual(response.status_code, 400)
        self.assertIn("Enabled shifts must not overlap on any working day.", response.data["errors"])
        self.line.refresh_from_db()
        self.assertEqual(self.line.default_ideal_cycle_time_seconds, Decimal("45.000"))
        self.assertEqual(ProductionShift.objects.filter(production_line=self.line).count(), 1)

    def test_break_outside_shift_is_rejected(self):
        shift = {**DAY_SHIFT, "breaks": [{"name": "Late", "start_time": "16:45", "end_time": "17:15"}]}
        response = self.put_line(shifts=[shift])
        self.assertEqual(response.status_code, 400)
        self.assertIn("inside its shift", " ".join(response.data["errors"]))

    def test_request_shape_is_validated(self):
        self.assertEqual(self.client.put(self.line_url, {"shifts": []}, format="json").status_code, 400)
        response = self.client.put(
            self.line_url, {"default_ideal_cycle_time_seconds": 5, "shifts": [], "plant": 2}, format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.put(self.line_url, [1], format="json").status_code, 400)

    def test_inheriting_stations_are_previewed(self):
        custom = make_station(station_name="Custom Station", ideal=60, ip_prefix="198.51.100.")
        custom.schedule_mode = "CUSTOM"
        custom.save(update_fields=["schedule_mode"])
        preview = self.client.get(self.line_url).data["inheriting_stations"]
        self.assertEqual([item["name"] for item in preview], ["Middle Testing"])
        self.assertTrue(preview[0]["inherits_cycle_time"] and preview[0]["inherits_schedule"])

    def test_unknown_or_inactive_line_is_not_found(self):
        self.assertEqual(self.client.get("/api/v1/config/lines/999999/production-schedule/").status_code, 404)
        self.line.is_active = False
        self.line.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.line_url).status_code, 404)
        self.assertEqual(self.put_line().status_code, 404)

    def test_only_superusers_can_read_or_change_schedules(self):
        self.client.force_authenticate(self.operator)
        self.assertEqual(self.client.get(self.line_url).status_code, 403)
        self.assertEqual(self.put_line().status_code, 403)
        self.assertEqual(self.put_station().status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.station_url).status_code, 403)

    def test_session_put_requires_csrf_token(self):
        client = APIClient(enforce_csrf_checks=True)
        client.login(username="root", password="pw")
        body = {"default_ideal_cycle_time_seconds": 45, "shifts": []}
        self.assertEqual(client.put(self.line_url, body, format="json").status_code, 403)
        client.get("/api/v1/auth/csrf/")
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.put(self.line_url, body, format="json", HTTP_X_CSRFTOKEN=token).status_code, 200)


class StationScheduleApiTests(ScheduleApiTestCase):
    def setUp(self):
        super().setUp()
        self.put_line(cycle_time=45, shifts=[DAY_SHIFT])

    def test_new_station_inherits_line_defaults(self):
        data = self.client.get(self.station_url).data
        self.assertEqual((data["cycle_time_mode"], data["schedule_mode"]), ("INHERIT", "INHERIT"))
        effective = data["effective"]
        self.assertEqual((effective["cycle_time_seconds"], effective["cycle_time_source"]), (45, "line"))
        self.assertIsNone(effective["idle_timeout_minutes"])
        self.assertIsNone(effective["idle_threshold_seconds"])
        self.assertEqual(effective["schedule_source"], "line")
        self.assertEqual(effective["shifts"][0]["breaks"][0]["name"], "Lunch")
        self.assertEqual(effective["working_days"], [1, 2, 3, 4, 5, 6])
        self.assertFalse(effective["monitoring_enabled"])
        self.assertEqual(data["line_defaults"]["default_ideal_cycle_time_seconds"], 45)

    def test_cycle_time_override_is_independent_of_the_station_idle_timeout(self):
        response = self.put_station(
            cycle_time_mode="CUSTOM", ideal_cycle_time_seconds=60, idle_timeout_minutes=2.5,
        )
        self.assertEqual(response.status_code, 200, response.data)
        effective = response.data["effective"]
        self.assertEqual((effective["cycle_time_seconds"], effective["cycle_time_source"]), (60, "station"))
        self.assertEqual((effective["idle_timeout_minutes"], effective["idle_threshold_seconds"]), (2.5, 150))
        self.assertEqual(effective["schedule_source"], "line")

    def test_station_idle_timeout_is_saved_as_seconds_from_minutes(self):
        response = self.put_station(idle_timeout_minutes=3)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["idle_timeout_minutes"], 3)
        self.assertEqual(response.data["effective"]["idle_threshold_seconds"], 180)
        self.station.refresh_from_db()
        self.assertEqual(self.station.no_result_alert_threshold_seconds, 180)

    def test_station_idle_timeout_can_be_cleared(self):
        self.put_station(idle_timeout_minutes=2)
        response = self.put_station(idle_timeout_minutes=None)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["idle_timeout_minutes"])
        self.assertIsNone(response.data["effective"]["idle_threshold_seconds"])

    def test_custom_schedule_uses_station_shifts(self):
        response = self.put_station(schedule_mode="CUSTOM", shifts=[NIGHT_SHIFT])
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["shifts"][0]["name"], "Night")
        effective = response.data["effective"]
        self.assertEqual(effective["schedule_source"], "station")
        self.assertEqual([item["name"] for item in effective["shifts"]], ["Night"])
        self.assertEqual(ProductionShift.objects.filter(station=self.station).count(), 1)

    def test_line_changes_reach_inheriting_but_not_custom_stations(self):
        custom = make_station(station_name="Custom Station", ip_prefix="198.51.100.")
        custom_url = f"/api/v1/config/stations/{custom.pk}/production-schedule/"
        self.client.put(custom_url, {
            "cycle_time_mode": "CUSTOM", "ideal_cycle_time_seconds": 90,
            "schedule_mode": "CUSTOM", "shifts": [NIGHT_SHIFT],
        }, format="json")
        self.put_line(cycle_time=30, shifts=[{**DAY_SHIFT, "name": "Long day", "end_time": "19:00"}])

        inherited = self.effective()
        self.assertEqual(inherited["cycle_time_seconds"], 30)
        self.assertIsNone(inherited["idle_threshold_seconds"])
        self.assertEqual(inherited["shifts"][0]["name"], "Long day")
        overridden = self.client.get(custom_url).data["effective"]
        self.assertEqual((overridden["cycle_time_seconds"], overridden["shifts"][0]["name"]), (90, "Night"))

    def test_restoring_line_defaults_drops_station_overrides(self):
        self.put_station(cycle_time_mode="CUSTOM", ideal_cycle_time_seconds=60,
                         schedule_mode="CUSTOM", shifts=[NIGHT_SHIFT])
        self.put_line(cycle_time=50, shifts=[DAY_SHIFT])
        response = self.put_station()
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["ideal_cycle_time_seconds"])
        self.assertEqual(response.data["shifts"], [])
        self.assertFalse(ProductionShift.objects.filter(station=self.station).exists())
        effective = response.data["effective"]
        self.assertEqual((effective["cycle_time_seconds"], effective["cycle_time_source"]), (50, "line"))
        self.assertEqual(effective["shifts"][0]["name"], "Shift 1")

    def test_disabled_shifts_and_breaks_are_not_effective(self):
        shifts = [
            {**DAY_SHIFT, "breaks": [{**DAY_SHIFT["breaks"][0], "is_enabled": False}]},
            {**NIGHT_SHIFT, "is_enabled": False},
        ]
        response = self.put_station(schedule_mode="CUSTOM", shifts=shifts)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data["shifts"]), 2)
        self.assertEqual([item["name"] for item in response.data["effective"]["shifts"]], ["Shift 1"])
        self.assertEqual(response.data["effective"]["shifts"][0]["breaks"], [])

    def test_missing_configuration_is_reported(self):
        self.put_line(cycle_time=None, shifts=[])
        effective = self.effective()
        self.assertFalse(effective["monitoring_enabled"])
        issues = ["Idle timeout is not configured.", "No enabled shift is configured."]
        self.assertEqual(effective["issues"], issues)
        self.assertEqual(self.put_station(schedule_mode="CUSTOM", shifts=[]).data["effective"]["issues"], issues)

    def test_override_payloads_are_validated(self):
        cases = [
            {"cycle_time_mode": "CUSTOM"},
            {"cycle_time_mode": "CUSTOM", "ideal_cycle_time_seconds": 0},
            {"cycle_time_mode": "CUSTOM", "ideal_cycle_time_seconds": -1},
            {"ideal_cycle_time_seconds": 30},
            {"schedule_mode": "CUSTOM"},
            {"shifts": [DAY_SHIFT]},
            {"schedule_mode": "SOMETIMES"},
            {"idle_timeout_minutes": 0},
            {"idle_timeout_minutes": -1},
            {"idle_timeout_minutes": "not a number"},
            {"idle_timeout_minutes": True},
            {"idle_timeout_minutes": 1441},
            {"schedule_mode": "CUSTOM", "shifts": [DAY_SHIFT, {**DAY_SHIFT, "name": "Copy"}]},
            {"station_id": "OTHER"},
        ]
        for body in cases:
            with self.subTest(body=body):
                self.assertEqual(self.put_station(**body).status_code, 400)
        self.station.refresh_from_db()
        self.assertEqual((self.station.cycle_time_mode, self.station.schedule_mode), ("INHERIT", "INHERIT"))

    def test_unknown_station_is_not_found(self):
        self.assertEqual(self.client.get("/api/v1/config/stations/999999/production-schedule/").status_code, 404)

    def test_legacy_cycle_time_patch_switches_mode(self):
        url = f"/api/v1/config/stations/{self.station.pk}/"
        response = self.client.patch(url, {"ideal_cycle_time_seconds": 12.5}, format="json")
        self.assertEqual((response.data["cycle_time_mode"], response.data["effective_ideal_cycle_time_seconds"]),
                         ("CUSTOM", 12.5))
        response = self.client.patch(url, {"ideal_cycle_time_seconds": None}, format="json")
        self.assertEqual((response.data["cycle_time_mode"], response.data["effective_ideal_cycle_time_seconds"]),
                         ("INHERIT", 45))

    def test_station_created_with_a_cycle_time_overrides_the_line(self):
        response = self.client.post(
            "/api/v1/config/stations/", {"line_id": self.line.pk, "name": "Coil Winding",
                                         "ideal_cycle_time_seconds": 9.5}, format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["cycle_time_mode"], "CUSTOM")

    def test_dashboard_shows_the_inherited_cycle_time(self):
        self.client.force_authenticate(self.admin)
        hierarchy = self.client.get("/api/v1/dashboard/hierarchy/").data
        station = hierarchy["plants"][0]["lines"][0]["stations"][0]
        self.assertEqual(station["ideal_cycle_time_seconds"], 45.0)


class CycleTimeModeMigrationTests(TransactionTestCase):
    """Existing stations keep their own cycle time as a CUSTOM override; none is invented."""

    before, after = [("core", "0010_station_maintenance")], [("core", "0013_station_cycle_time_mode_constraint")]

    def test_backfill_marks_configured_stations_custom(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        apps = executor.loader.project_state(self.before).apps
        plant = apps.get_model("core", "Plant").objects.create(name="BGLIIN", plant_id="BGLIIN")
        line = apps.get_model("core", "ProductionLine").objects.create(plant=plant, name="20 Amp", line_id="20-AMP")
        Station = apps.get_model("core", "Station")
        Station.objects.create(production_line=line, name="Configured", station_id="A",
                               event_detection_config={}, ideal_cycle_time_seconds=Decimal("12.5"))
        Station.objects.create(production_line=line, name="Unconfigured", station_id="B", event_detection_config={})

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.after)
        Station = executor.loader.project_state(self.after).apps.get_model("core", "Station")
        modes = {s.station_id: (s.cycle_time_mode, s.ideal_cycle_time_seconds) for s in Station.objects.all()}
        self.assertEqual(modes, {"A": ("CUSTOM", Decimal("12.500")), "B": ("INHERIT", None)})
        line = executor.loader.project_state(self.after).apps.get_model("core", "ProductionLine").objects.get()
        self.assertIsNone(line.default_ideal_cycle_time_seconds)
