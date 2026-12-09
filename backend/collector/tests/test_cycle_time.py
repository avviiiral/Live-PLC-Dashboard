from datetime import datetime, timedelta, timezone as dt_timezone

from django.test import SimpleTestCase

from collector.services.event_detector import ProductionEventDetector
from collector.services.station_runner import StationRunner
from collector.tests.test_station_runner import make_configuration

T0 = datetime(2026, 12, 2, 4, 30, tzinfo=dt_timezone.utc)


class Clock:
    """Independent monotonic and wall clocks so wall-clock jumps can be simulated."""

    def __init__(self):
        self.mono = 1000.0
        self.wall = T0

    def monotonic(self):
        return self.mono

    def now(self):
        return self.wall

    def advance(self, seconds, wall_jump=0.0):
        self.mono += seconds
        self.wall += timedelta(seconds=seconds + wall_jump)


class DetectorCycleTimeTests(SimpleTestCase):
    def setUp(self):
        self.detector = ProductionEventDetector(active_values=[1, 2], rearm_value=0, processing_value=3,
                                                max_poll_gap_seconds=5)

    def test_cycle_time_runs_from_processing_start_to_result(self):
        self.detector.observe(0, 10.0, T0)
        self.detector.observe(3, 11.0, T0 + timedelta(seconds=1))
        for second in range(12, 24):  # still processing, polled every second
            self.detector.observe(3, float(second), T0 + timedelta(seconds=second - 10))
        result = self.detector.observe(1, 23.5, T0 + timedelta(seconds=12.5))
        assert result is not None
        self.assertEqual(result.result, "PASS")
        assert result.cycle_time_seconds is not None
        self.assertAlmostEqual(result.cycle_time_seconds, 12.5)
        self.assertEqual(result.cycle_started_at, T0 + timedelta(seconds=1))

    def test_duration_uses_monotonic_clock_not_wall_clock(self):
        self.detector.observe(0, 1.0, T0)
        self.detector.observe(3, 2.0, T0)
        result = self.detector.observe(2, 6.0, T0 - timedelta(hours=1))  # wall clock moved backwards
        assert result is not None
        self.assertEqual(result.result, "FAIL")
        assert result.cycle_time_seconds is not None
        self.assertAlmostEqual(result.cycle_time_seconds, 4.0)

    def test_idle_reset_restarts_timing(self):
        self.detector.observe(0, 1.0)
        self.detector.observe(3, 2.0)
        self.detector.observe(0, 3.0)
        self.detector.observe(3, 4.0)
        result = self.detector.observe(1, 5.5)
        assert result is not None and result.cycle_time_seconds is not None
        self.assertAlmostEqual(result.cycle_time_seconds, 1.5)

    def test_invalidated_cycle_still_reports_result_without_time(self):
        self.detector.observe(0, 1.0)
        self.detector.observe(3, 2.0)
        self.detector.invalidate_cycle_timing()
        result = self.detector.observe(1, 3.0)
        assert result is not None
        self.assertEqual(result.result, "PASS")
        self.assertIsNone(result.cycle_time_seconds)
        self.detector.observe(0, 4.0)
        self.detector.observe(3, 5.0)
        result = self.detector.observe(1, 6.0)
        assert result is not None and result.cycle_time_seconds is not None
        self.assertAlmostEqual(result.cycle_time_seconds, 1.0)

    def test_large_poll_gap_discards_the_measurement(self):
        self.detector.observe(0, 1.0)
        self.detector.observe(3, 2.0)
        result = self.detector.observe(1, 9.0)  # 7 s without an observation, limit is 5 s
        assert result is not None
        self.assertEqual(result.result, "PASS")
        self.assertIsNone(result.cycle_time_seconds)

    def test_result_without_timestamps_keeps_legacy_behaviour(self):
        self.detector.observe(0)
        self.detector.observe(3)
        result = self.detector.observe(1)
        assert result is not None
        self.assertEqual((result.result, result.raw_value), ("PASS", 1))
        self.assertIsNone(result.cycle_time_seconds)
        self.assertIsNone(result.cycle_started_at)

    def test_result_without_observed_processing_is_recorded_without_cycle_time(self):
        self.detector.observe(0, 1.0)
        result = self.detector.observe(1, 2.0)
        assert result is not None
        self.assertEqual(result.result, "PASS")
        self.assertEqual(result.raw_value, 1)
        self.assertIsNone(result.cycle_started_at)
        self.assertIsNone(result.cycle_time_seconds)


class RunnerCycleTimeTests(SimpleTestCase):
    def setUp(self):
        self.clock = Clock()
        plant, line, station = make_configuration()
        self.runner = StationRunner(plant, line, station, clock=self.clock.monotonic, wall_clock=self.clock.now)
        self.plc = self.runner.adapters["PLC-1"]

    def tearDown(self):
        self.runner.disconnect_all()

    def test_event_carries_cycle_start_completion_and_duration(self):
        self.runner.poll_once()
        self.clock.advance(1)
        self.plc.set_value("Result_MW3112", 3)
        self.runner.poll_once()
        start_wall = self.clock.wall
        for _ in range(9):
            self.clock.advance(1)
            self.runner.poll_once()
        self.clock.advance(1, wall_jump=3600)  # NTP correction must not affect the duration
        self.plc.set_value("Result_MW3112", 1)
        [event] = self.runner.poll_once()
        self.assertEqual(event.result, "PASS")
        assert event.cycle_time_seconds is not None
        self.assertAlmostEqual(event.cycle_time_seconds, 10.0)
        self.assertEqual(event.cycle_start_at, start_wall)
        self.assertEqual(event.occurred_at, self.clock.wall)

    def test_read_failure_during_cycle_yields_null_cycle_time(self):
        self.runner.poll_once()
        self.plc.set_value("Result_MW3112", 3)
        self.runner.poll_once()
        self.plc.disconnect()
        original = self.plc.read_all
        self.plc.read_all = lambda: (_ for _ in ()).throw(ConnectionError("cable unplugged"))
        self.clock.advance(1)
        self.runner.poll_once()
        self.plc.read_all = original
        self.clock.advance(self.runner.reconnect_interval_seconds)
        self.plc.set_value("Result_MW3112", 1)
        [event] = self.runner.poll_once()
        self.assertEqual(event.result, "PASS")
        self.assertIsNone(event.cycle_time_seconds)

    def test_plc_cycles_are_timed_independently(self):
        # Polls stay within the stall limit (5 x 200 ms result polling); longer gaps
        # discard the measurement, see test_large_poll_gap_discards_the_measurement.
        other = self.runner.adapters["PLC-2"]
        self.runner.poll_once()
        self.plc.set_value("Result_MW3112", 3)
        self.runner.poll_once()
        for second in range(5):
            self.clock.advance(1)
            if second == 1:
                other.set_value("Result_MW3112", 3)
            if second < 4:
                self.runner.poll_once()
        self.plc.set_value("Result_MW3112", 1)
        other.set_value("Result_MW3112", 2)
        events = {event.plc_id: event for event in self.runner.poll_once()}
        assert events["PLC-1"].cycle_time_seconds is not None and events["PLC-2"].cycle_time_seconds is not None
        self.assertAlmostEqual(events["PLC-1"].cycle_time_seconds, 5.0)
        self.assertAlmostEqual(events["PLC-2"].cycle_time_seconds, 3.0)
