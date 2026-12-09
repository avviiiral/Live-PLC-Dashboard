import threading
from datetime import timedelta
from unittest.mock import Mock

from django.test import TestCase
from django.utils import timezone

from collector.services.collector_service import StationCollector, build_station_collectors
from core.models import PLCDevice, PLCLiveSnapshot
from core.services.station_tables import clear_schema_cache
from core.tests.factories import make_station


class LiveSnapshotTests(TestCase):
    def setUp(self):
        clear_schema_cache()
        self.station = make_station(plcs=("PLC_01", "PLC_02"))
        [self.collector] = build_station_collectors(plc_mode="mock")
        self.runner = self.collector.runner
        # Persist a snapshot on every poll instead of once per station polling interval.
        self.collector.snapshot_interval_seconds = 0

    def tearDown(self):
        self.runner.disconnect_all()

    def snapshot(self, code):
        return PLCLiveSnapshot.objects.get(plc__plc_id=code, plc__station=self.station)

    def test_snapshots_are_updated_in_place(self):
        self.collector.poll_once()
        first = self.snapshot("PLC_01").last_success_at
        # Only the result tag is polled continuously; measurements are read with a completed result.
        self.assertNotIn("Coil_Short_MW3008", self.snapshot("PLC_01").tag_values)
        adapter = self.runner.adapters["PLC_01"]
        adapter.set_value("Coil_Short_MW3008", 125)
        adapter.set_value("Result_MW3112", 1)
        self.collector.poll_once()
        self.collector.poll_once()
        self.assertEqual(PLCLiveSnapshot.objects.count(), 2)
        snapshot = self.snapshot("PLC_01")
        self.assertEqual(snapshot.connection_status, "CONNECTED")
        self.assertEqual(snapshot.tag_values["Coil_Short_MW3008"], 125)
        self.assertEqual(snapshot.tag_values["Result_MW3112"], 1)
        assert first is not None and snapshot.last_success_at is not None
        self.assertGreaterEqual(snapshot.last_success_at, first)

    def test_each_plc_has_an_independent_snapshot(self):
        self.collector.poll_once()  # both PLCs are observed idle
        for code, value in (("PLC_01", 11), ("PLC_02", 22)):
            self.runner.adapters[code].set_value("Coil_Short_MW3008", value)
            self.runner.adapters[code].set_value("Result_MW3112", 1)
        self.collector.poll_once()  # each PLC completes a cycle and its measurements are captured
        self.runner.adapters["PLC_02"].read_tag = Mock(side_effect=ConnectionError("PLC_02 unreachable"))
        self.collector.poll_once()
        healthy, broken = self.snapshot("PLC_01"), self.snapshot("PLC_02")
        self.assertEqual((healthy.connection_status, healthy.tag_values["Coil_Short_MW3008"]), ("CONNECTED", 11))
        self.assertEqual(broken.connection_status, "ERROR")
        self.assertIn("PLC_02 unreachable", broken.last_error)
        self.assertEqual(broken.tag_values["Coil_Short_MW3008"], 22)  # last known reading is kept
        assert broken.last_attempt_at is not None and broken.last_success_at is not None
        self.assertGreater(broken.last_attempt_at, broken.last_success_at)

    def test_status_transitions_update_the_plc_record(self):
        self.collector.poll_once()
        device = PLCDevice.objects.get(station=self.station, plc_id="PLC_01")
        self.assertEqual(device.connection_status, "CONNECTED")
        self.assertIsNotNone(device.last_seen_at)

    def test_collector_shutdown_marks_plcs_disconnected(self):
        self.collector.poll_once()
        stop = threading.Event()
        stop.set()
        self.collector.run_forever(stop_event=stop)
        self.assertEqual(
            set(PLCLiveSnapshot.objects.values_list("connection_status", flat=True)), {"DISCONNECTED"},
        )

    def test_snapshot_failure_does_not_block_event_delivery(self):
        saved = []
        collector = StationCollector(self.runner, save_event=saved.append,
                                     save_snapshots=Mock(side_effect=RuntimeError("db locked")))
        collector.poll_once()
        self.runner.adapters["PLC_01"].set_value("Result_MW3112", 3)
        collector.poll_once()
        self.runner.adapters["PLC_01"].set_value("Result_MW3112", 1)
        result = collector.poll_once()
        self.assertEqual((result["delivered"], result["snapshots"]), (1, 0))
        self.assertEqual(saved[0].result, "PASS")

    def test_collector_persists_full_cycle_with_cycle_time(self):
        self.collector.poll_once()
        adapter = self.runner.adapters["PLC_02"]
        adapter.set_value("Result_MW3112", 3)
        self.collector.poll_once()
        adapter.set_value("Result_MW3112", 2)
        result = self.collector.poll_once()
        self.assertEqual(result["delivered"], 1)
        event = self.station.production_events.get()
        self.assertEqual((event.result, event.plc.plc_id), ("FAIL", "PLC_02"))
        assert event.cycle_time_seconds is not None and event.cycle_start_at is not None
        self.assertGreaterEqual(event.cycle_time_seconds, 0)
        self.assertLess(event.occurred_at - event.cycle_start_at, timedelta(seconds=5))
        self.assertLessEqual(event.occurred_at, timezone.now())
