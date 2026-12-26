from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import override_settings
from rest_framework.test import APIClient, APITestCase

from core.models import MachineStateInterval, PLCLiveSnapshot, PLCTag, Role, Station, UserProfile
from core.services.station_tables import clear_schema_cache
from core.tests.factories import ist, make_event, make_station

TODAY = ist(2026, 12, 2, 12, 0)
ENDPOINTS = ("hierarchy", "summary", "hourly", "station-live", "recent-events")


def url(name):
    return f"/api/v1/dashboard/{name}/"

def add_machine_state_history(station, intervals):
    """Attach state tags and complete RUNNING/IDLE history to every PLC."""
    station.machine_state_config = {"running_values": [1], "stopped_values": [0]}
    station.save(update_fields=["machine_state_config"])
    for plc in station.plcs.filter(is_active=True):
        tag_name = "Machine_Run_MW200"
        PLCTag.objects.create(
            plc=plc, name=tag_name, address="MW200",
            role=PLCTag.TagRole.MACHINE_STATE,
        )
        for state, started_at, ended_at in intervals:
            MachineStateInterval.objects.create(
                station=station, plc=plc, state=state,
                started_at=started_at, last_observed_at=ended_at, ended_at=ended_at,
                source_tag=tag_name, raw_value=1 if state == MachineStateInterval.State.RUNNING else 0,
                connection_status="CONNECTED",
            )


@patch("core.services.time_buckets.timezone.now", lambda: TODAY)
@patch("core.services.analytics.timezone.now", lambda: TODAY)
class DashboardAPITests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("root", "root@example.com", "pw")
        cls.operator = User.objects.create_user("operator", password="pw")
        cls.middle = make_station(plcs=("PLC_01", "PLC_02"), ideal=12)
        cls.final = make_station(station_name="Final Testing", plcs=("PLC_01",), ideal=9.5)
        cls.winding = make_station(line_name="32 Amp Auto", station_name="Coil Winding")
        cls.pune = make_station(plant_name="Pune Assembly", line_name="Relay Line", station_name="End of Line Test")
        cls.line = cls.middle.production_line
        cls.plant = cls.line.plant
        events = [
            (cls.middle, ist(2026, 12, 2, 9, 5), "PASS", "PLC_01", 12.0),
            (cls.middle, ist(2026, 12, 2, 9, 40), "PASS", "PLC_02", 14.0),
            (cls.middle, ist(2026, 12, 2, 10, 59, 59), "FAIL", "PLC_01", None),
            (cls.middle, ist(2026, 12, 2, 11, 0, 0), "PASS", "PLC_02", 13.0),
            (cls.final, ist(2026, 12, 2, 0, 0, 0), "PASS", None, 9.0),
            (cls.final, ist(2026, 12, 2, 23, 59, 59), "FAIL", None, 10.0),
            (cls.winding, ist(2026, 12, 2, 9, 30), "PASS", None, 20.0),
            (cls.pune, ist(2026, 12, 2, 9, 10), "PASS", None, 30.0),
            # Outside the default day (2 December, Asia/Kolkata).
            (cls.middle, ist(2026, 12, 1, 23, 59, 59), "PASS", "PLC_01", 11.0),
            (cls.middle, ist(2026, 12, 3, 0, 0, 0), "FAIL", "PLC_01", 11.0),
        ]
        for station, moment, result, plc, cycle in events:
            make_event(station, moment, result=result, plc_code=plc, cycle_time=cycle)
        role, _ = Role.objects.get_or_create(
            code="HOD_MANAGER", defaults={"name": "HOD / Manager"},
        )
        profile = UserProfile.objects.create(user=cls.operator, role=role)
        profile.assigned_lines.set([cls.line])

    def setUp(self):
        clear_schema_cache()
        self.client = APIClient()
        # Aggregation tests exercise the global Super User view. Non-superuser
        # row-level access is covered separately below.
        self.client.force_authenticate(self.admin)

    def get(self, name, **params):
        response = self.client.get(url(name), params)
        self.assertEqual(response.status_code, 200, getattr(response, "data", response))
        return response.data

    # Authorization ---------------------------------------------------------

    def test_anonymous_requests_are_rejected(self):
        anonymous = APIClient()
        for name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(anonymous.get(url(name)).status_code, 403)

    def test_scoped_authenticated_user_can_read_assigned_analytics(self):
        self.client.force_authenticate(self.operator)
        params = {
            "hierarchy": {},
            "summary": {"line_id": self.line.pk, "date_from": "2026-12-02", "date_to": "2026-12-02"},
            "hourly": {"line_id": self.line.pk, "date_from": "2026-12-02", "date_to": "2026-12-02"},
            "station-live": {"station_id": self.middle.pk},
            "recent-events": {"line_id": self.line.pk, "date_from": "2026-12-02", "date_to": "2026-12-02"},
        }
        for name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.get(url(name), params[name]).status_code, 200)

    def test_plc_addresses_are_only_shown_to_superusers(self):
        PLCLiveSnapshot.objects.create(
            plc=self.middle.plcs.get(plc_id="PLC_01"), connection_status="ERROR",
            last_error="TCP error talking to 192.0.2.10", last_attempt_at=TODAY,
        )
        self.client.force_authenticate(self.operator)
        operator_view = self.get("station-live", station_id=self.middle.pk)
        plc = next(item for item in operator_view["plcs"] if item["code"] == "PLC_01")
        self.assertNotIn("ip_address", plc)
        self.assertNotIn("address", plc["tags"][0])
        self.assertNotIn("192.0.2.10", plc["last_error"])
        self.assertNotIn("table_name", operator_view["station"])

        self.client.force_authenticate(self.admin)
        admin_view = self.get("station-live", station_id=self.middle.pk)
        plc = next(item for item in admin_view["plcs"] if item["code"] == "PLC_01")
        self.assertTrue(plc["ip_address"].startswith("192.0.2."))
        self.assertEqual(plc["tags"][0]["address"], "MW3112")
        self.assertIn("192.0.2.10", plc["last_error"])

    # Hierarchy -------------------------------------------------------------

    def test_hierarchy_lists_active_plants_lines_and_stations(self):
        Station.objects.filter(pk=self.winding.pk).update(is_active=False)
        data = self.get("hierarchy")
        self.assertEqual([plant["name"] for plant in data["plants"]], ["BGLIIN", "Pune Assembly"])
        bgliin = data["plants"][0]
        self.assertEqual([line["name"] for line in bgliin["lines"]], ["20 Amp Manual", "32 Amp Auto"])
        manual = bgliin["lines"][0]
        self.assertEqual([station["name"] for station in manual["stations"]], ["Final Testing", "Middle Testing"])
        self.assertEqual(manual["stations"][1]["ideal_cycle_time_seconds"], 12.0)
        self.assertEqual(manual["stations"][1]["active_plcs"], 2)
        self.assertEqual(bgliin["lines"][1]["stations"], [])
        self.assertEqual((data["timezone"], data["today"]), ("Asia/Kolkata", "2026-12-02"))

    # Aggregation levels ----------------------------------------------------

    def test_all_plants_summary(self):
        data = self.get("summary")
        self.assertEqual(data["scope"]["level"], "all")
        self.assertEqual(data["hierarchy"], {"plants": 2, "lines": 3, "stations": 4, "plcs": 5})
        production = data["production"]
        self.assertEqual((production["total"], production["pass"], production["fail"]), (8, 6, 2))
        self.assertEqual(production["pass_rate"], 75.0)
        self.assertEqual(production["cycle_time_samples"], 7)
        self.assertAlmostEqual(production["avg_cycle_time_seconds"], (12 + 14 + 13 + 9 + 10 + 20 + 30) / 7, places=3)
        self.assertEqual(data["breakdown"]["level"], "plant")
        self.assertEqual({item["name"]: item["total"] for item in data["breakdown"]["items"]},
                         {"BGLIIN": 7, "Pune Assembly": 1})
        self.assertEqual(len(data["stations"]), 4)
        self.assertEqual(data["ideal"]["stations_missing_ideal"], 2)

    def test_plant_summary(self):
        data = self.get("summary", plant_id=self.plant.pk)
        self.assertEqual(data["scope"]["level"], "plant")
        self.assertEqual(data["production"]["total"], 7)
        self.assertEqual(data["hierarchy"], {"plants": 1, "lines": 2, "stations": 3, "plcs": 4})
        self.assertEqual({item["name"]: item["total"] for item in data["breakdown"]["items"]},
                         {"20 Amp Manual": 6, "32 Amp Auto": 1})
        stations = {item["name"]: item for item in data["stations"]}
        self.assertEqual(set(stations), {"Middle Testing", "Final Testing", "Coil Winding"})
        self.assertEqual(stations["Middle Testing"]["ideal_cycle_time_seconds"], 12.0)
        self.assertAlmostEqual(stations["Middle Testing"]["avg_cycle_time_seconds"], 13.0)
        self.assertIsNone(stations["Coil Winding"]["ideal_cycle_time_seconds"])

    def test_line_summary(self):
        data = self.get("summary", line_id=self.line.pk)
        self.assertEqual(data["scope"]["level"], "line")
        self.assertEqual(data["scope"]["plant"]["name"], "BGLIIN")
        self.assertEqual((data["production"]["total"], data["production"]["fail"]), (6, 2))
        self.assertEqual(data["breakdown"]["level"], "station")
        self.assertEqual({item["name"]: item["total"] for item in data["breakdown"]["items"]},
                         {"Middle Testing": 4, "Final Testing": 2})

    def test_station_summary_with_ideal_and_capacity(self):
        data = self.get("summary", station_id=self.middle.pk)
        self.assertEqual(data["scope"]["level"], "station")
        self.assertEqual((data["production"]["total"], data["production"]["pass"], data["production"]["fail"]), (4, 3, 1))
        self.assertEqual(data["production"]["pass_rate"], 75.0)
        self.assertAlmostEqual(data["production"]["avg_cycle_time_seconds"], 13.0)
        self.assertEqual((data["production"]["min_cycle_time_seconds"], data["production"]["max_cycle_time_seconds"]), (12.0, 14.0))
        self.assertEqual(data["ideal"]["ideal_cycle_time_seconds"], 12.0)
        self.assertTrue(data["ideal"]["configured"])
        self.assertEqual(data["ideal"]["capacity"], {"per_hour": 300.0})
        self.assertEqual(data["breakdown"]["level"], "plc")
        self.assertEqual({item["code"]: item["total"] for item in data["breakdown"]["items"]}, {"PLC_01": 2, "PLC_02": 2})

    def test_station_without_ideal_reports_configuration_required(self):
        data = self.get("summary", station_id=self.winding.pk)
        self.assertFalse(data["ideal"]["configured"])
        self.assertIsNone(data["ideal"]["ideal_cycle_time_seconds"])
        self.assertEqual(data["ideal"]["capacity"], {"per_hour": None})

    def test_station_oee_uses_schedule_maintenance_cycle_time_and_quality(self):
        # 12-second ideal cycle, 3 PASS + 1 FAIL. At the test time (12:00),
        # four shift hours have elapsed and the 10-minute break is excluded.
        from datetime import time
        from core.models import ProductionShift, ShiftBreak

        shift = ProductionShift.objects.create(
            production_line=self.line,
            name="Day",
            start_time=time(8, 0),
            end_time=time(16, 0),
            working_days=127,
            is_enabled=True,
        )
        ShiftBreak.objects.create(
            shift=shift, name="Tea", start_time=time(10, 0), end_time=time(10, 10),
            is_enabled=True,
        )
        data = self.get("summary", station_id=self.middle.pk)
        oee = data["stations"][0]["oee"]
        # The station has two active PLCs; its elapsed shift is 2 x 3h50m
        # of resource time (the break is excluded for both PLCs).
        self.assertEqual(oee["scheduled_seconds"], 27600.0)
        self.assertEqual(oee["maintenance_excluded_seconds"], 0.0)
        self.assertEqual(oee["quality_percent"], 75.0)
        self.assertIsNone(oee["availability_percent"])
        self.assertIsNone(oee["performance_percent"])
        self.assertIsNone(oee["oee_percent"])
        self.assertIn("Machine-state tags", oee["reason"])

    def test_station_oee_requires_machine_state_for_each_active_plc(self):
        from datetime import time
        from core.models import PLCTag, ProductionShift

        ProductionShift.objects.create(
            production_line=self.line, name="Day", start_time=time(8, 0),
            end_time=time(16, 0), working_days=127, is_enabled=True,
        )
        # Configure a state tag on only one of the station's two PLCs.
        PLCTag.objects.create(
            plc=self.middle.plcs.first(), name="Machine_Run_MW200",
            address="MW200", role=PLCTag.TagRole.MACHINE_STATE,
        )
        oee = self.get("summary", station_id=self.middle.pk)["stations"][0]["oee"]
        self.assertIsNone(oee["oee_percent"])
        self.assertIn("Machine-state tags", oee["reason"])
        self.assertIn("PLC_02", oee["reason"])
        self.assertIsNone(oee["operating_seconds"])
    def test_oee_operating_time_is_dynamic_for_one_two_or_three_plcs(self):
        from datetime import time
        from core.models import MachineStateInterval, PLCTag, ProductionShift, ShiftBreak
        from core.services.analytics import _plc_state_coverage
        from core.services.production_schedule import resolve_config

        start = ist(2026, 12, 2, 8, 0)
        end = ist(2026, 12, 2, 12, 0)
        for plc_count in (1, 2, 3):
            station = make_station(
                plant_name=f"Plant {plc_count} PLCs",
                line_name=f"Line {plc_count} PLCs",
                station_name=f"Station {plc_count} PLCs",
                plcs=tuple(f"PLC_{index}" for index in range(1, plc_count + 1)),
                ideal=12,
            )
            station.machine_state_config = {"running_values": [1], "stopped_values": [0]}
            station.save(update_fields=["machine_state_config"])
            shift = ProductionShift.objects.create(
                production_line=station.production_line, name="Day",
                start_time=time(8, 0), end_time=time(16, 0),
                working_days=127, is_enabled=True,
            )
            ShiftBreak.objects.create(
                shift=shift, name="Tea", start_time=time(10, 0),
                end_time=time(10, 10), is_enabled=True,
            )
            for plc in station.plcs.all():
                PLCTag.objects.create(
                    plc=plc, name="Machine_Run_MW200", address="MW200",
                    role=PLCTag.TagRole.MACHINE_STATE,
                )
                MachineStateInterval.objects.create(
                    station=station, plc=plc, state=MachineStateInterval.State.RUNNING,
                    started_at=start, last_observed_at=ist(2026, 12, 2, 10, 0),
                    ended_at=ist(2026, 12, 2, 10, 0), source_tag="Machine_Run_MW200",
                    raw_value=1, connection_status="CONNECTED",
                )
                MachineStateInterval.objects.create(
                    station=station, plc=plc, state=MachineStateInterval.State.IDLE,
                    started_at=ist(2026, 12, 2, 10, 10), last_observed_at=end,
                    ended_at=end, source_tag="Machine_Run_MW200",
                    raw_value=0, connection_status="CONNECTED",
                )

            result = _plc_state_coverage(station, resolve_config(station), start, end)
            self.assertTrue(result["complete"])
            self.assertEqual(result["plc_count"], plc_count)
            self.assertEqual(result["scheduled"], 13_800.0 * plc_count)
            self.assertEqual(result["operating"], 7_200.0 * plc_count)
            self.assertEqual(result["idle"], 6_600.0 * plc_count)
    def test_oee_is_unavailable_without_cycle_time_or_shift(self):
        data = self.get("summary", station_id=self.winding.pk)
        oee = data["stations"][0]["oee"]
        self.assertIsNone(oee["oee_percent"])
        self.assertEqual(oee["reason"], "Ideal cycle time is not configured.")

    # Dates and hourly buckets ----------------------------------------------

    def test_date_filtering(self):
        self.assertEqual(self.get("summary", date_from="2026-12-01")["production"]["total"], 1)
        self.assertEqual(self.get("summary", date_from="2026-12-03", date_to="2026-12-03")["production"]["total"], 1)
        self.assertEqual(self.get("summary", date_from="2026-12-01", date_to="2026-12-03")["production"]["total"], 10)
        self.assertEqual(self.get("summary", date_from="2026-11-01")["production"]["total"], 0)

    def test_invalid_dates_are_rejected(self):
        for params in ({"date_from": "02-12-2026"}, {"date_from": "2026-12-03", "date_to": "2026-12-01"},
                       {"date_from": "2026-01-01", "date_to": "2026-12-31"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(url("summary"), params).status_code, 400)

    def test_hourly_buckets_cover_the_local_day(self):
        data = self.get("hourly", station_id=self.middle.pk)
        buckets = data["buckets"]
        self.assertEqual(len(buckets), 24)
        self.assertEqual(buckets[0]["hour_start"], "2026-12-02T00:00:00+05:30")
        self.assertEqual(buckets[-1]["hour_end"], "2026-12-03T00:00:00+05:30")
        by_label = {bucket["label"][:5]: bucket for bucket in buckets}
        self.assertEqual((by_label["09:00"]["total"], by_label["09:00"]["pass"]), (2, 2))
        self.assertAlmostEqual(by_label["09:00"]["avg_cycle_time_seconds"], 13.0)
        self.assertEqual((by_label["10:00"]["total"], by_label["10:00"]["fail"]), (1, 1))
        self.assertIsNone(by_label["10:00"]["avg_cycle_time_seconds"])
        self.assertEqual(by_label["11:00"]["total"], 1)  # 11:00:00 opens the next bucket
        self.assertTrue(by_label["12:00"]["is_current"])
        self.assertTrue(by_label["13:00"]["is_future"])
        self.assertEqual(sum(bucket["total"] for bucket in buckets), 4)
        self.assertEqual(data["ideal_cycle_time_seconds"], 12.0)
        self.assertEqual(data["target_units_per_hour"], 300.0)
        self.assertFalse(data["mixed_stations"])

    def test_hourly_oee_uses_station_schedule_breaks_and_ideal_cycle_time(self):
        from datetime import time
        from core.models import ProductionShift, ShiftBreak

        shift = ProductionShift.objects.create(
            production_line=self.line,
            name="Day",
            start_time=time(8, 0),
            end_time=time(12, 0),
            working_days=127,
            is_enabled=True,
        )
        ShiftBreak.objects.create(
            shift=shift,
            name="Tea",
            start_time=time(10, 0),
            end_time=time(10, 15),
            is_enabled=True,
        )
        add_machine_state_history(self.middle, [
            (MachineStateInterval.State.RUNNING, ist(2026, 12, 2, 8, 0), ist(2026, 12, 2, 10, 0)),
            (MachineStateInterval.State.RUNNING, ist(2026, 12, 2, 10, 15), ist(2026, 12, 2, 12, 0)),
        ])
        data = self.get("hourly", station_id=self.middle.pk)
        by_hour = {row["label"][:5]: row for row in data["buckets"]}

        nine = by_hour["09:00"]["oee"]
        self.assertEqual(nine["scheduled_seconds"], 7200.0)
        self.assertEqual(nine["operating_seconds"], 7200.0)
        self.assertEqual(nine["total"], 2)
        self.assertEqual(nine["pass"], 2)
        self.assertEqual(nine["quality_percent"], 100.0)
        self.assertIsNotNone(nine["oee_percent"])

        ten = by_hour["10:00"]["oee"]
        # The 10:00–10:15 configured break is excluded from scheduled time.
        self.assertEqual(ten["scheduled_seconds"], 5400.0)
        self.assertEqual(ten["operating_seconds"], 5400.0)
        self.assertEqual(ten["total"], 1)

        current = by_hour["12:00"]["oee"]
        self.assertEqual(current["scheduled_seconds"], 0.0)
        self.assertEqual(current["total"], 0)
        self.assertIsNone(current["oee_percent"])
        self.assertEqual(current["reason"], "No scheduled operating time has elapsed in this hour.")
        self.assertIsNone(by_hour["13:00"]["oee"]["oee_percent"])
        self.assertEqual(by_hour["13:00"]["oee"]["reason"], "Hour is in the future.")

    def test_current_hour_oee_uses_elapsed_shift_time_and_live_production(self):
        from datetime import time
        from core.models import ProductionShift

        current_time = ist(2026, 12, 2, 9, 30)
        shift = ProductionShift.objects.create(
            production_line=self.line,
            name="Day",
            start_time=time(8, 0),
            end_time=time(16, 0),
            working_days=127,
            is_enabled=True,
        )
        # The event fixture already contains two PASS results in the 09:00
        # bucket. The current-hour schedule denominator must stop at 09:30.
        add_machine_state_history(self.middle, [
            (MachineStateInterval.State.RUNNING, ist(2026, 12, 2, 8, 0), current_time),
        ])
        with (
            patch("core.services.analytics.timezone.now", return_value=current_time),
            patch("core.services.time_buckets.timezone.now", return_value=current_time),
        ):
            data = self.get("hourly", station_id=self.middle.pk)
        current = next(row for row in data["buckets"] if row["is_current"])["oee"]
        self.assertEqual(current["scheduled_seconds"], 3600.0)
        self.assertEqual(current["operating_seconds"], 3600.0)
        self.assertEqual(current["total"], 1)
        self.assertEqual(current["pass"], 1)
        self.assertEqual(current["quality_percent"], 100.0)
        self.assertIsNotNone(current["availability_percent"])
        self.assertIsNotNone(current["performance_percent"])
        self.assertIsNotNone(current["oee_percent"])
        self.assertTrue(current["oee_percent"] > 0)

    def test_hourly_oee_is_unavailable_without_cycle_time_or_shift(self):
        data = self.get("hourly", station_id=self.winding.pk)
        nine = next(row for row in data["buckets"] if row["label"].startswith("09:"))
        self.assertIsNone(nine["oee"]["oee_percent"])
        self.assertIsNotNone(nine["oee"]["reason"])

    def test_hourly_cycle_time_falls_back_to_same_plc_production_interval(self):
        plc = self.middle.plcs.get(plc_id="PLC_01")
        make_event(self.middle, ist(2026, 12, 2, 8, 10), result="PASS", plc_code=plc.plc_id, cycle_time=None)
        make_event(self.middle, ist(2026, 12, 2, 8, 20), result="FAIL", plc_code=plc.plc_id, cycle_time=None)

        data = self.get("hourly", station_id=self.middle.pk)
        by_label = {bucket["label"][:5]: bucket for bucket in data["buckets"]}
        self.assertEqual(by_label["08:00"]["cycle_time_samples"], 0)
        self.assertIsNone(by_label["08:00"]["avg_cycle_time_seconds"])
        self.assertEqual(by_label["08:00"]["idle_time_seconds"], 540.0)
        self.assertEqual(by_label["08:00"]["idle_gap_count"], 1)

        summary = self.get("summary", station_id=self.middle.pk)
        # The 10-minute inter-cycle gap is classified as 9 minutes of excess
        # idle time, not as a 10-minute production cycle.
        self.assertEqual(summary["production"]["cycle_time_samples"], 3)
        self.assertEqual(summary["production"]["avg_cycle_time_seconds"], 13.0)
        self.assertEqual(summary["production"]["idle_time_seconds"], 14759.0)
        self.assertEqual(summary["production"]["idle_threshold_seconds"], 60.0)

    def test_hourly_midnight_edges(self):
        buckets = self.get("hourly", station_id=self.final.pk)["buckets"]
        self.assertEqual((buckets[0]["total"], buckets[-1]["total"]), (1, 1))
        self.assertEqual(sum(bucket["total"] for bucket in buckets), 2)

    def test_hourly_line_and_plant_aggregation(self):
        line = self.get("hourly", line_id=self.line.pk)
        plant = self.get("hourly", plant_id=self.plant.pk)
        self.assertEqual(sum(bucket["total"] for bucket in line["buckets"]), 6)
        self.assertEqual(sum(bucket["total"] for bucket in plant["buckets"]), 7)
        self.assertTrue(plant["mixed_stations"])
        self.assertIsNone(plant["ideal_cycle_time_seconds"])
        # Middle Testing has two PLCs but one station-level 12s cycle time:
        # 300 units/hour. Final Testing contributes 3600 / 9.5 = 378.95.
        self.assertEqual(line["target_units_per_hour"], 678.95)
        self.assertEqual(plant["target_units_per_hour"], 678.95)

    # Scope validation ------------------------------------------------------

    def test_mismatched_or_unknown_scope(self):
        other_line = self.winding.production_line
        self.assertEqual(self.client.get(url("summary"), {"station_id": self.middle.pk, "line_id": other_line.pk}).status_code, 400)
        self.assertEqual(self.client.get(url("summary"), {"line_id": self.pune.production_line.pk, "plant_id": self.plant.pk}).status_code, 400)
        self.assertEqual(self.client.get(url("summary"), {"station_id": 999999}).status_code, 404)
        self.assertEqual(self.client.get(url("summary"), {"plant_id": "abc"}).status_code, 400)

    # Recent events and live status ----------------------------------------

    def test_recent_events_are_scoped_ordered_and_limited(self):
        data = self.get("recent-events", station_id=self.middle.pk, limit=2)
        times = [event["occurred_at"] for event in data["events"]]
        self.assertEqual(times, ["2026-12-02T05:30:00+00:00", "2026-12-02T05:29:59+00:00"])
        self.assertIn("tag_values", data["events"][0])
        everything = self.get("recent-events", limit=100)
        self.assertEqual(len(everything["events"]), 8)
        self.assertNotIn("tag_values", everything["events"][0])
        self.assertEqual(self.client.get(url("recent-events"), {"limit": 0}).status_code, 400)
        self.assertEqual(self.client.get(url("recent-events"), {"limit": "x"}).status_code, 400)

    def test_live_status_and_connectivity(self):
        plc1, plc2 = self.middle.plcs.order_by("plc_id")
        PLCLiveSnapshot.objects.create(plc=plc1, connection_status="CONNECTED", tag_values={"Result_MW3112": 3},
                                       last_success_at=TODAY - timedelta(seconds=2), last_attempt_at=TODAY)
        PLCLiveSnapshot.objects.create(plc=plc2, connection_status="CONNECTED", tag_values={},
                                       last_success_at=TODAY - timedelta(minutes=5), last_attempt_at=TODAY)
        final_plc = self.final.plcs.get()
        PLCLiveSnapshot.objects.create(plc=final_plc, connection_status="ERROR", last_error="timeout",
                                       last_attempt_at=TODAY)
        live = self.get("station-live", station_id=self.middle.pk)
        statuses = {plc["code"]: plc["status"] for plc in live["plcs"]}
        self.assertEqual(statuses, {"PLC_01": "CONNECTED", "PLC_02": "STALE"})
        tags = {tag["name"]: tag["value"] for tag in live["plcs"][0]["tags"]}
        self.assertEqual(tags, {"Result_MW3112": 3, "Coil_Short_MW3008": None})

        summary = self.get("summary", line_id=self.line.pk)
        self.assertEqual(summary["connectivity"]["active_plcs"], 3)
        self.assertEqual(summary["connectivity"]["connected"], 1)
        self.assertEqual(summary["connectivity"]["disconnected"], 2)
        self.assertEqual(summary["connectivity"]["by_status"]["STALE"], 1)
        self.assertEqual(summary["connectivity"]["by_status"]["ERROR"], 1)
        self.assertEqual(self.get("summary")["connectivity"]["by_status"]["UNKNOWN"], 2)

    @override_settings(LIVE_SNAPSHOT_STALE_SECONDS=600)
    def test_stale_threshold_is_configurable(self):
        PLCLiveSnapshot.objects.create(plc=self.middle.plcs.get(plc_id="PLC_02"), connection_status="CONNECTED",
                                       last_success_at=TODAY - timedelta(minutes=5), last_attempt_at=TODAY)
        live = self.get("station-live", station_id=self.middle.pk)
        self.assertEqual({plc["code"]: plc["status"] for plc in live["plcs"]}["PLC_02"], "CONNECTED")


class IdealCycleTimeConfigurationTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("root", "root@example.com", "pw")
        self.operator = User.objects.create_user("operator", password="pw")
        self.station = make_station()
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.url = f"/api/v1/config/stations/{self.station.pk}/"

    def test_superuser_sets_and_clears_ideal_cycle_time(self):
        response = self.client.patch(self.url, {"ideal_cycle_time_seconds": 12.25}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["ideal_cycle_time_seconds"], 12.25)
        self.station.refresh_from_db()
        self.assertEqual(str(self.station.ideal_cycle_time_seconds), "12.250")
        self.assertEqual(self.client.get(self.url).data["ideal_cycle_time_seconds"], 12.25)
        listing = self.client.get("/api/v1/config/stations/", {"line_id": self.station.production_line.pk}).data
        self.assertEqual(listing[0]["ideal_cycle_time_seconds"], 12.25)
        response = self.client.patch(self.url, {"ideal_cycle_time_seconds": None}, format="json")
        self.assertIsNone(response.data["ideal_cycle_time_seconds"])

    def test_invalid_values_are_rejected(self):
        for value in (0, -3, "abc", True, "NaN", "Infinity", 10 ** 7, "1e400", "0.0004"):
            with self.subTest(value=value):
                response = self.client.patch(self.url, {"ideal_cycle_time_seconds": value}, format="json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.patch(self.url, {"name": "x"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(self.url, {}, format="json").status_code, 400)
        self.station.refresh_from_db()
        self.assertIsNone(self.station.ideal_cycle_time_seconds)

    def test_only_superusers_can_change_it(self):
        self.client.force_authenticate(self.operator)
        self.assertEqual(self.client.patch(self.url, {"ideal_cycle_time_seconds": 5}, format="json").status_code, 403)

    def test_session_patch_requires_csrf_token(self):
        client = APIClient(enforce_csrf_checks=True)
        client.login(username="root", password="pw")
        self.assertEqual(client.patch(self.url, {"ideal_cycle_time_seconds": 5}, format="json").status_code, 403)
        client.get("/api/v1/auth/csrf/")
        token = client.cookies["csrftoken"].value
        response = client.patch(self.url, {"ideal_cycle_time_seconds": 5}, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
