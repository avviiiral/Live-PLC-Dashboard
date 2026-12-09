from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import MachineStateInterval, Station, Role, UserProfile
from core.services.analytics import Scope, resolve_period
from core.services.machine_state import machine_utilization
from core.services.plc_excel import PLCWorkbookError, parse_plc_workbook
from core.tests.factories import ist, make_station
from core.tests.test_plc_excel import make_workbook

STATE_TAG = "Machine_Run_MW200"
TAGS = (("Result_MW3112", "MW3112", "result"), ("Coil_Short_MW3008", "MW3008", "measurement"),
        (STATE_TAG, "MW200", "machine_state"))
MAPPING = {"running_values": [1], "stopped_values": [0], "idle_alert_threshold_seconds": 600}
DAY = {"date_from": "2026-12-02", "date_to": "2026-12-02"}
AFTER_DAY = ist(2026, 12, 3, 1, 0)


def tracked_station(name="Middle Testing", plcs=("PLC_01",), mapping=MAPPING, **kwargs):
    station = make_station(station_name=name, plcs=plcs, tags=TAGS, **kwargs)
    station.machine_state_config = mapping
    station.save()
    return station


def interval(station, state, start, end, plc="PLC_01", open_=False, next_state=""):
    return MachineStateInterval.objects.create(
        station=station, plc=station.plcs.get(plc_id=plc), state=state, started_at=start,
        last_observed_at=end, ended_at=None if open_ else end, next_state=next_state,
        source_tag=STATE_TAG, connection_status="CONNECTED",
    )


def utilization(scope, now=AFTER_DAY, params=DAY):
    return machine_utilization(scope, resolve_period(params), now=now)


class UtilizationTests(TestCase):
    def setUp(self):
        self.station = tracked_station()

    def assertInvariants(self, data):
        for figures in [data["summary"], *data["hourly"]]:
            running, idle = figures["running_seconds"], figures["idle_seconds"]
            self.assertAlmostEqual(running + idle + figures["unknown_seconds"], figures["elapsed_seconds"], places=3)
            self.assertAlmostEqual(running + idle, figures["monitored_seconds"], places=3)
            if figures["monitored_seconds"]:
                self.assertEqual(figures["utilization_percent"] + figures["idle_percent"], 100)
            else:
                self.assertIsNone(figures["utilization_percent"])

    def test_intervals_are_split_at_reporting_hour_boundaries(self):
        interval(self.station, "RUNNING", ist(2026, 12, 2, 9, 0), ist(2026, 12, 2, 10, 45))
        interval(self.station, "IDLE", ist(2026, 12, 2, 10, 45), ist(2026, 12, 2, 11, 15))
        data = utilization(Scope(station=self.station))
        hours = data["hourly"]
        self.assertEqual(len(hours), 24)
        self.assertEqual(hours[10]["hour_start"], "2026-12-02T10:00:00+05:30")
        self.assertEqual((hours[9]["running_seconds"], hours[9]["idle_seconds"]), (3600, 0))
        self.assertEqual((hours[10]["running_seconds"], hours[10]["idle_seconds"]), (2700, 900))
        self.assertEqual((hours[11]["idle_seconds"], hours[11]["unknown_seconds"]), (900, 2700))
        self.assertEqual(data["summary"]["running_seconds"], 6300)
        self.assertEqual(data["summary"]["idle_seconds"], 1800)
        self.assertEqual(data["summary"]["utilization_percent"], 77.78)
        self.assertEqual(data["summary"]["idle_percent"], 22.22)
        self.assertEqual((data["status"], data["timezone"], data["date"]), ("available", "Asia/Kolkata", "2026-12-02"))
        self.assertInvariants(data)

    def test_overnight_interval_is_split_between_days(self):
        interval(self.station, "RUNNING", ist(2026, 12, 2, 23, 30), ist(2026, 12, 3, 0, 30))
        first = utilization(Scope(station=self.station), now=ist(2026, 12, 4))
        second = utilization(Scope(station=self.station), now=ist(2026, 12, 4),
                             params={"date_from": "2026-12-03", "date_to": "2026-12-03"})
        self.assertEqual((first["hourly"][23]["running_seconds"], first["summary"]["running_seconds"]), (1800, 1800))
        self.assertEqual((second["hourly"][0]["running_seconds"], second["summary"]["running_seconds"]), (1800, 1800))
        self.assertInvariants(first)
        self.assertInvariants(second)

    def test_unknown_intervals_are_not_idle_time(self):
        interval(self.station, "RUNNING", ist(2026, 12, 2, 9, 0), ist(2026, 12, 2, 10, 0))
        interval(self.station, "UNKNOWN", ist(2026, 12, 2, 10, 0), ist(2026, 12, 2, 11, 0))
        summary = utilization(Scope(station=self.station))["summary"]
        self.assertEqual((summary["idle_seconds"], summary["utilization_percent"]), (0, 100))
        self.assertEqual(summary["unknown_seconds"], 86400 - 3600)

    def test_unobserved_time_of_an_open_interval_is_unknown(self):
        # Collector stopped at 09:30 without closing the RUNNING interval; it is now 12:00.
        interval(self.station, "RUNNING", ist(2026, 12, 2, 9, 0), ist(2026, 12, 2, 9, 30), open_=True)
        data = utilization(Scope(station=self.station), now=ist(2026, 12, 2, 12, 0))
        self.assertEqual(data["summary"]["running_seconds"], 1800)
        self.assertEqual(data["summary"]["elapsed_seconds"], 12 * 3600)
        self.assertEqual((data["hourly"][13]["elapsed_seconds"], data["hourly"][13]["is_future"]), (0, True))
        self.assertInvariants(data)

    def test_zero_monitored_time_returns_null_percentages(self):
        data = utilization(Scope(station=self.station))
        self.assertEqual(data["status"], "available")
        self.assertEqual((data["summary"]["monitored_seconds"], data["summary"]["unknown_seconds"]), (0, 86400))
        self.assertIsNone(data["summary"]["utilization_percent"])
        self.assertIsNone(data["summary"]["idle_percent"])
        self.assertInvariants(data)

    def test_missing_configuration_reports_no_figures(self):
        no_mapping = tracked_station("Final Testing", mapping={})
        no_tag = make_station(station_name="Coil Winding")
        no_tag.machine_state_config = MAPPING
        no_tag.save()
        invalid = tracked_station("Bad Mapping", mapping={"running_values": "1"})
        for station in (no_mapping, no_tag, invalid):
            with self.subTest(station=station.name):
                data = utilization(Scope(station=station))
                self.assertEqual((data["status"], data["message"]), ("not_configured", "Machine state tag not configured"))
                self.assertIsNone(data["summary"]["running_seconds"])
                self.assertIsNone(data["hourly"][0]["idle_seconds"])
                self.assertEqual(data["alerts"], [])

    def test_each_plc_is_one_machine(self):
        station = tracked_station("Final Testing", plcs=("PLC_01", "PLC_02"))
        interval(station, "RUNNING", ist(2026, 12, 2, 9, 0), ist(2026, 12, 2, 10, 0), plc="PLC_01")
        interval(station, "IDLE", ist(2026, 12, 2, 9, 0), ist(2026, 12, 2, 10, 0), plc="PLC_02")
        data = utilization(Scope(station=station))
        self.assertEqual(data["configuration"]["machines"], 2)
        self.assertEqual((data["summary"]["elapsed_seconds"], data["summary"]["utilization_percent"]), (2 * 86400, 50))
        self.assertEqual(data["hourly"][9]["elapsed_seconds"], 7200)
        self.assertInvariants(data)

    def test_line_and_plant_utilization_are_weighted_by_monitored_time(self):
        other = tracked_station("Final Testing")
        interval(self.station, "RUNNING", ist(2026, 12, 2, 8, 0), ist(2026, 12, 2, 11, 0))
        interval(self.station, "IDLE", ist(2026, 12, 2, 11, 0), ist(2026, 12, 2, 12, 0))  # 75 %
        interval(other, "RUNNING", ist(2026, 12, 2, 8, 0), ist(2026, 12, 2, 9, 0))  # 100 %
        line = self.station.production_line
        for scope in (Scope(plant=line.plant, line=line), Scope(plant=line.plant)):
            data = utilization(scope)
            self.assertEqual(data["summary"]["utilization_percent"], 80.0)  # not (75 + 100) / 2
            self.assertEqual(data["configuration"]["configured_stations"], 2)
            self.assertInvariants(data)

    def test_hourly_production_and_cycle_time_are_reported_alongside(self):
        from core.tests.factories import make_event

        make_event(self.station, ist(2026, 12, 2, 9, 10), cycle_time=12.0)
        make_event(self.station, ist(2026, 12, 2, 9, 20), cycle_time=14.0)
        hour = utilization(Scope(station=self.station))["hourly"][9]
        self.assertEqual((hour["total_production"], hour["avg_cycle_time_seconds"]), (2, 13.0))


@override_settings(MACHINE_IDLE_ALERT_THRESHOLD_SECONDS=900)
class IdleAlertTests(TestCase):
    NOW = ist(2026, 12, 2, 12, 0)

    def setUp(self):
        self.station = tracked_station(plcs=("PLC_01", "PLC_02", "PLC_03"))

    def alerts(self, station=None):
        return utilization(Scope(station=station or self.station), now=self.NOW)["alerts"]

    def minutes_ago(self, minutes):
        return self.NOW - timedelta(minutes=minutes)

    def test_alert_only_after_the_station_threshold_is_crossed(self):
        interval(self.station, "IDLE", self.minutes_ago(5), self.NOW, open_=True)
        self.assertEqual(self.alerts(), [])
        MachineStateInterval.objects.update(started_at=self.minutes_ago(20))
        [alert] = self.alerts()
        self.assertEqual((alert["status"], alert["current_state"], alert["threshold_seconds"]), ("active", "IDLE", 600))
        self.assertEqual(alert["idle_seconds"], 1200)
        self.assertEqual(datetime.fromisoformat(alert["alerted_at"]), self.minutes_ago(10))
        self.assertEqual((alert["station"]["name"], alert["plc"]["code"]), ("Middle Testing", "PLC_01"))

    def test_one_alert_per_episode_and_threshold(self):
        row = interval(self.station, "IDLE", self.minutes_ago(20), self.NOW, open_=True)
        first, second = self.alerts(), self.alerts()
        self.assertEqual([alert["id"] for alert in first], [f"{row.pk}:600"])
        self.assertEqual(first, second)

    def test_default_threshold_applies_without_a_station_override(self):
        self.station.machine_state_config = {"running_values": [1], "stopped_values": [0]}
        self.station.save()
        interval(self.station, "IDLE", self.minutes_ago(14), self.NOW, open_=True)
        self.assertEqual(self.alerts(), [])
        MachineStateInterval.objects.update(started_at=self.minutes_ago(16))
        self.assertEqual(self.alerts()[0]["threshold_seconds"], 900)

    def test_recovery_is_reported_once_the_machine_runs_again(self):
        interval(self.station, "IDLE", self.minutes_ago(30), self.minutes_ago(2), next_state="RUNNING")
        interval(self.station, "IDLE", self.minutes_ago(90), self.minutes_ago(40), plc="PLC_02", next_state="RUNNING")
        interval(self.station, "IDLE", self.minutes_ago(30), self.minutes_ago(2), plc="PLC_03", next_state="UNKNOWN")
        [alert] = self.alerts()
        self.assertEqual((alert["status"], alert["current_state"], alert["plc"]["code"]), ("recovered", "RUNNING", "PLC_01"))
        self.assertEqual(datetime.fromisoformat(alert["recovered_at"]), self.minutes_ago(2))

    def test_unobserved_machine_is_unknown_and_its_idle_time_stops_growing(self):
        interval(self.station, "IDLE", self.minutes_ago(30), self.minutes_ago(10), open_=True)
        [alert] = self.alerts()
        self.assertEqual((alert["current_state"], alert["idle_seconds"]), ("UNKNOWN", 1200))

    def test_no_alert_without_machine_state_configuration(self):
        self.station.machine_state_config = {}
        self.station.save()
        interval(self.station, "IDLE", self.minutes_ago(60), self.NOW, open_=True)
        self.assertEqual(self.alerts(), [])


@patch("core.services.machine_state.timezone.now", lambda: AFTER_DAY)
class MachineUtilizationAPITests(TestCase):
    url = "/api/v1/dashboard/machine-utilization/"

    def setUp(self):
        self.station = tracked_station()
        self.client = APIClient()

        user = get_user_model().objects.create_user(
            "operator",
            password="pw",
        )

        role, _ = Role.objects.get_or_create(
            code="PLANT_HEAD",
            defaults={"name": "Plant Head"},
        )

        profile = UserProfile.objects.create(
            user=user,
            role=role,
        )

        profile.assigned_lines.set([
            self.station.production_line,
        ])

        self.client.force_authenticate(user)

    def test_requires_authentication(self):
        self.assertEqual(APIClient().get(self.url).status_code, 403)

    def test_returns_scope_summary_hourly_and_alerts(self):
        interval(self.station, "RUNNING", ist(2026, 12, 2, 9, 0), ist(2026, 12, 2, 10, 0))
        response = self.client.get(self.url, {"station_id": self.station.pk, **DAY})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["scope"]["station"]["name"], "Middle Testing")
        self.assertEqual(response.data["summary"]["running_seconds"], 3600)
        self.assertEqual(len(response.data["hourly"]), 24)
        self.assertEqual(response.data["alerts"], [])

    def test_invalid_filters_are_rejected(self):
        self.assertEqual(self.client.get(self.url, {"station_id": "abc"}).status_code, 400)
        self.assertEqual(self.client.get(self.url, {"date_from": "02-12-2026"}).status_code, 400)
        self.assertEqual(self.client.get(self.url, {"station_id": 99999}).status_code, 404)


class MachineStateConfigurationTests(TestCase):
    def setUp(self):
        self.station = make_station(tags=TAGS, ideal=12)
        self.client = APIClient()
        self.client.force_authenticate(get_user_model().objects.create_superuser("root", "root@example.com", "pw"))
        self.url = f"/api/v1/config/stations/{self.station.pk}/"

    @patch("core.api.views.collector_runtime.reload_if_running", return_value="reloaded")
    def test_superuser_sets_and_clears_the_mapping_and_collectors_reload(self, reload):
        response = self.client.patch(self.url, {"machine_state_config": {"running_values": [1, 3], "stopped_values": [0]}}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["collector_reload"], "reloaded")
        self.assertEqual(response.data["machine_state_tag_count"], 1)
        self.station.refresh_from_db()
        self.assertEqual(self.station.machine_state_config,
                         {"running_values": [1, 3], "stopped_values": [0], "idle_alert_threshold_seconds": None})
        self.assertEqual(str(self.station.ideal_cycle_time_seconds), "12.000")  # untouched
        self.client.patch(self.url, {"machine_state_config": None}, format="json")
        self.station.refresh_from_db()
        self.assertEqual(self.station.machine_state_config, {})
        self.assertEqual(reload.call_count, 2)

    @patch("core.api.views.collector_runtime.reload_if_running")
    def test_invalid_mappings_are_rejected(self, reload):
        for config in ({"running_values": [1], "stopped_values": [1]}, {"running_values": [], "stopped_values": [0]},
                       {"running_values": [1]}, {"running_values": [1], "stopped_values": [0], "other": 1},
                       {"running_values": [1], "stopped_values": [0], "idle_alert_threshold_seconds": 0}, "running"):
            with self.subTest(config=config):
                self.assertEqual(self.client.patch(self.url, {"machine_state_config": config}, format="json").status_code, 400)
        self.station.refresh_from_db()
        self.assertEqual(self.station.machine_state_config, {})
        reload.assert_not_called()

    @patch("core.api.views.collector_runtime.reload_if_running")
    def test_ideal_cycle_time_update_does_not_reload_collectors(self, reload):
        self.assertEqual(self.client.patch(self.url, {"ideal_cycle_time_seconds": 9}, format="json").status_code, 200)
        reload.assert_not_called()


class MachineStateWorkbookTests(TestCase):
    def setUp(self):
        self.station = Station.objects.get(pk=make_station().pk)

    def rows(self, *state_tags):
        base = ["PLC_1", "PLC One", "192.168.0.1", "siemens_s7", 0, 1]
        return [[*base, "Result_MW3112", "MW3112", "int16", "result"],
                *[[*base, name, address, "int16", "machine_state"] for name, address in state_tags]]

    def test_machine_state_role_is_accepted(self):
        [plc] = parse_plc_workbook(make_workbook(self.rows((STATE_TAG, "MW200"))), self.station)
        self.assertEqual([tag["role"] for tag in plc["tags"]], ["result", "machine_state"])

    def test_at_most_one_machine_state_tag_per_plc(self):
        with self.assertRaises(PLCWorkbookError) as raised:
            parse_plc_workbook(make_workbook(self.rows((STATE_TAG, "MW200"), ("Machine_Busy_MW202", "MW202"))), self.station)
        self.assertIn("at most one machine_state tag", str(raised.exception.errors))
