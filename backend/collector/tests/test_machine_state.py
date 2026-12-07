from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase

from collector.services.collector_service import build_station_collectors
from collector.services.machine_state import MachineStateRecorder
from collector.services.station_runner import MachineStateSample, StationRunner
from collector.tests.test_cycle_time import T0, Clock
from collector.tests.test_station_runner import make_configuration
from core.models import MachineStateInterval
from core.services.station_tables import clear_schema_cache
from core.tests.factories import make_station

RUNNING, IDLE, UNKNOWN = "RUNNING", "IDLE", "UNKNOWN"
STATE_TAG = "Machine_Run_MW200"
MAPPING = {"running_values": [1], "stopped_values": [0]}
TAGS = (("Result_MW3112", "MW3112", "result"), ("Coil_Short_MW3008", "MW3008", "measurement"),
        (STATE_TAG, "MW200", "machine_state"))


def machine_configuration(mapping=MAPPING):
    """Station whose PLC-1 has a machine-state tag; PLC-2 has none."""
    plant, line, station = make_configuration()
    station["machine_state"] = mapping
    plc = station["plcs"][0]
    state_tag = {"name": STATE_TAG, "address": "MW200", "data_type": "int16", "role": "machine_state"}
    station["plcs"][0] = {**plc, "tags": [*plc["tags"], state_tag]}
    return plant, line, station


class RunnerMachineStateTests(SimpleTestCase):
    def setUp(self):
        self.clock = Clock()
        self.runner = StationRunner(*machine_configuration(), clock=self.clock.monotonic, wall_clock=self.clock.now)
        self.plc = self.runner.adapters["PLC-1"]

    def tearDown(self):
        self.runner.disconnect_all()

    def poll(self, seconds=1.0):
        self.clock.advance(seconds)
        self.runner.poll_once()
        return self.runner.drain_state_samples()

    def test_only_plcs_with_a_machine_state_tag_are_tracked(self):
        self.assertEqual(self.runner.state_tags, {"PLC-1": STATE_TAG})

    def test_configured_values_map_to_running_idle_and_unknown(self):
        for raw, expected in ((1, RUNNING), (0, IDLE), (7, UNKNOWN)):
            self.plc.set_value(STATE_TAG, raw)
            [sample] = self.poll()
            self.assertEqual((sample.state, sample.raw_value, sample.observed_at), (expected, raw, self.clock.wall))
        self.assertIn("not a configured running or stopped value", sample.detail)

    def test_signal_is_read_once_per_station_polling_interval(self):
        reads = []
        original = self.plc.read_tag
        self.plc.read_tag = lambda name: reads.append(name) or original(name)
        for _ in range(4):
            self.poll(0.2)  # result polling cadence
        self.assertEqual(reads.count(STATE_TAG), 1)
        self.poll(1.0)
        self.assertEqual(reads.count(STATE_TAG), 2)
        self.assertEqual(reads.count("Result_MW3112"), 5)

    def test_read_failure_is_unknown_not_idle(self):
        self.plc.set_value(STATE_TAG, 0)
        self.poll()
        self.plc.read_tag = Mock(side_effect=ConnectionError("cable unplugged"))
        [sample] = self.poll()
        self.assertEqual((sample.state, sample.connection_status), (UNKNOWN, "ERROR"))
        self.assertIn("cable unplugged", sample.detail)

    def test_failed_state_read_never_interrupts_production_collection(self):
        original = self.plc.read_tag
        self.plc.read_tag = lambda name: (_ for _ in ()).throw(IOError("bad address")) if name == STATE_TAG else original(name)
        [sample] = self.poll()
        self.assertEqual((sample.state, sample.raw_value), (UNKNOWN, None))
        self.assertIn("bad address", sample.detail)
        self.assertTrue(self.plc.is_connected)
        self.assertEqual(self.runner.plc_states["PLC-1"].status, "CONNECTED")
        self.plc.set_value("Result_MW3112", 1)
        [event] = self.runner.poll_once()  # PASS is still detected on the next result poll
        self.assertEqual(event.result, "PASS")

    def test_missing_mapping_disables_machine_state(self):
        runner = StationRunner(*machine_configuration(mapping={}))
        self.addCleanup(runner.disconnect_all)
        runner.poll_once()
        self.assertEqual((runner.state_tags, runner.drain_state_samples()), ({}, []))

    def test_invalid_mapping_is_rejected(self):
        for mapping in ({"running_values": [1], "stopped_values": [1]}, {"running_values": [], "stopped_values": [0]},
                        {"running_values": [True], "stopped_values": [0]}, {"running_values": [70000], "stopped_values": [0]}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                StationRunner(*machine_configuration(mapping))


class RecorderTests(TestCase):
    def setUp(self):
        self.station = make_station(plcs=("PLC_01", "PLC_02"), tags=TAGS)
        self.recorder = self.new_recorder()

    def new_recorder(self):
        line = self.station.production_line
        return MachineStateRecorder(line.plant.plant_id, line.line_id, self.station.station_id, max_gap_seconds=15)

    @staticmethod
    def at(seconds):
        return T0 + timedelta(seconds=seconds)

    def record(self, state, *seconds, plc="PLC_01", recorder=None, **extra):
        return (recorder or self.recorder)([
            MachineStateSample(plc_id=plc, state=state, observed_at=self.at(second), source_tag=STATE_TAG, **extra)
            for second in seconds
        ])

    def rows(self, plc="PLC_01"):
        return list(
            MachineStateInterval.objects.filter(plc__plc_id=plc).order_by("started_at", "id")
            .values_list("state", "previous_state", "next_state", "started_at", "last_observed_at", "ended_at")
        )

    def test_running_idle_running_transitions(self):
        self.record(RUNNING, 0, 1, 2)
        self.record(IDLE, 3, 4)
        self.record(RUNNING, 5)
        at = self.at
        self.assertEqual(self.rows(), [
            (RUNNING, "", IDLE, at(0), at(3), at(3)),
            (IDLE, RUNNING, RUNNING, at(3), at(5), at(5)),
            (RUNNING, IDLE, "", at(5), at(5), None),
        ])

    def test_duplicate_and_out_of_order_samples_only_extend_the_heartbeat(self):
        self.record(RUNNING, 0, 0)
        self.record(RUNNING, 4)
        self.record(RUNNING, 2)
        self.assertEqual(self.rows(), [(RUNNING, "", "", self.at(0), self.at(4), None)])

    def test_disconnection_closes_at_last_reliable_observation_and_reconnection_starts_fresh(self):
        self.record(RUNNING, 0, 2)
        self.record(UNKNOWN, 5, 8, connection_status="ERROR", detail="cable unplugged")
        self.record(RUNNING, 9)
        at = self.at
        self.assertEqual(self.rows(), [
            (RUNNING, "", UNKNOWN, at(0), at(2), at(2)),
            (UNKNOWN, RUNNING, RUNNING, at(2), at(9), at(9)),
            (RUNNING, UNKNOWN, "", at(9), at(9), None),
        ])
        unknown = MachineStateInterval.objects.get(state=UNKNOWN)
        self.assertEqual((unknown.connection_status, unknown.detail), ("ERROR", "cable unplugged"))

    def test_collector_restart_does_not_credit_the_downtime(self):
        self.record(IDLE, 0, 10)
        self.record(IDLE, 100, recorder=self.new_recorder())  # 90 s without observations
        at = self.at
        self.assertEqual(self.rows(), [
            (IDLE, "", "", at(0), at(10), at(10)),
            (IDLE, "", "", at(100), at(100), None),
        ])

    def test_quick_restart_continues_the_same_idle_episode(self):
        self.record(IDLE, 0)
        episode = MachineStateInterval.objects.get().pk
        self.record(IDLE, 5, recorder=self.new_recorder())
        self.assertEqual(list(MachineStateInterval.objects.values_list("pk", "last_observed_at")), [(episode, self.at(5))])

    def test_plcs_are_recorded_independently(self):
        self.record(RUNNING, 0, 1)
        self.record(IDLE, 0, 1, plc="PLC_02")
        self.assertEqual([row[0] for row in self.rows()], [RUNNING])
        self.assertEqual([row[0] for row in self.rows("PLC_02")], [IDLE])

    def test_database_failure_keeps_the_transition_timestamp(self):
        self.record(RUNNING, 0, 2)
        with patch.object(MachineStateInterval.objects, "create", side_effect=RuntimeError("database is locked")):
            with self.assertRaises(RuntimeError):
                self.record(IDLE, 3)
        self.assertEqual(self.rows(), [(RUNNING, "", "", self.at(0), self.at(2), None)])  # rolled back
        self.record(IDLE, 4)
        self.assertEqual(self.rows()[1][:4], (IDLE, RUNNING, "", self.at(3)))
        self.assertEqual(self.rows()[1][4], self.at(4))


class CollectorMachineStateTests(TestCase):
    def setUp(self):
        clear_schema_cache()
        self.station = make_station(plcs=("PLC_01",), tags=TAGS)
        self.station.machine_state_config = MAPPING
        self.station.save()
        [self.collector] = build_station_collectors(plc_mode="mock")
        self.runner = self.collector.runner
        self.addCleanup(self.runner.disconnect_all)

    def poll(self):
        self.runner.next_state_read_at["PLC_01"] = 0.0  # skip the 1 s station polling wait
        return self.collector.poll_once()

    def test_collector_persists_machine_state_transitions(self):
        adapter = self.runner.adapters["PLC_01"]
        adapter.set_value(STATE_TAG, 1)
        self.assertEqual(self.poll()["machine_states"], 1)
        adapter.set_value(STATE_TAG, 0)
        self.poll()
        states = list(MachineStateInterval.objects.order_by("started_at").values_list("state", "previous_state", "source_tag"))
        self.assertEqual(states, [(RUNNING, "", STATE_TAG), (IDLE, RUNNING, STATE_TAG)])

    def test_state_write_failure_never_blocks_polling(self):
        self.collector.record_states = Mock(side_effect=RuntimeError("database is locked"))
        self.assertEqual(self.poll()["machine_states"], 0)

    def test_station_without_mapping_has_no_recorder(self):
        self.station.machine_state_config = {}
        self.station.save()
        [collector] = build_station_collectors(plc_mode="mock")
        self.addCleanup(collector.runner.disconnect_all)
        self.assertIsNone(collector.record_states)
