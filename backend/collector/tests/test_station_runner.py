from django.test import SimpleTestCase

from collector.services.station_runner import StationRunner


def make_configuration():
    tags = [
        {"name": "Coil_Short_MW3008", "address": "MW3008", "data_type": "int16", "role": "measurement"},
        {"name": "Result_MW3112", "address": "MW3112", "data_type": "int16", "role": "result"},
    ]
    return (
        {"plant_id": "BGLIIN"},
        {"line_id": "20-AMP-MANUAL"},
        {
            "station_id": "MIDDLE-TESTING",
            "polling_interval_ms": 1000,
            "reconnect_interval_ms": 3000,
            "event_detection": {
                "trigger_tag": "Result_MW3112",
                "active_values": [1, 2],
                "rearm_value": 0,
                "processing_value": 3,
                "result_mapping": {"0": "IDLE", "1": "PASS", "2": "FAIL", "3": "PROCESSING"},
            },
            "plcs": [
                {"plc_id": "PLC-1", "name": "Mock PLC 1", "tags": tags},
                {"plc_id": "PLC-2", "name": "Mock PLC 2", "tags": tags},
            ],
        },
    )


class StationRunnerTests(SimpleTestCase):
    def setUp(self):
        plant, line, station = make_configuration()
        self.runner = StationRunner(plant, line, station)

    def tearDown(self):
        self.runner.disconnect_all()

    def test_only_reads_measurements_after_a_completed_result(self):
        adapter = self.runner.adapters["PLC-1"]
        calls = []
        original = adapter.read_measurements
        adapter.read_measurements = lambda trigger: (calls.append(trigger) or original(trigger))

        self.runner.poll_once()  # Initial idle observation.
        adapter.set_value("Result_MW3112", 3)
        self.runner.poll_once()  # Processing is not a completed event.
        self.assertEqual(calls, [])

        adapter.set_value("Coil_Short_MW3008", 2)
        adapter.set_value("Result_MW3112", 2)
        events = self.runner.poll_once()
        self.assertEqual(calls, ["Result_MW3112"])
        self.assertEqual(events[0].tag_values["Coil_Short_MW3008"], 2)

    def test_result_polling_and_idle_threshold_defaults(self):
        self.assertEqual(self.runner.result_polling_interval_ms, 200)
        self.assertEqual(self.runner.idle_threshold_seconds, 60)

    def test_first_poll_arms_both_plcs_at_zero(self):
        self.assertEqual(self.runner.poll_once(), [])
        self.assertEqual(self.runner.detectors["PLC-1"].state, "waiting_processing")
        self.assertEqual(self.runner.detectors["PLC-2"].state, "waiting_processing")

    def test_both_plcs_generate_independent_events(self):
        self.runner.poll_once()
        for plc_id in ("PLC-1", "PLC-2"):
            self.runner.adapters[plc_id].set_value("Result_MW3112", 3)
        self.assertEqual(self.runner.poll_once(), [])
        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 1)
        self.runner.adapters["PLC-2"].set_value("Result_MW3112", 2)
        events = self.runner.poll_once()
        self.assertEqual(len(events), 2)
        self.assertEqual(
            {event.plc_id: event.result for event in events},
            {"PLC-1": "PASS", "PLC-2": "FAIL"},
        )

    def test_direct_result_register_transition_is_saved_without_processing_value(self):
        self.runner.poll_once()  # Both PLC result registers are observed at idle (0).
        plc1 = self.runner.adapters["PLC-1"]
        plc1.set_value("Result_MW3112", 1)

        events = self.runner.poll_once()

        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].plc_id, events[0].result), ("PLC-1", "PASS"))
        self.assertIsNone(events[0].cycle_time_seconds)

        # A held result cannot produce another row until that PLC returns to idle.
        self.assertEqual(self.runner.poll_once(), [])
        plc1.set_value("Result_MW3112", 0)
        self.assertEqual(self.runner.poll_once(), [])
        plc1.set_value("Result_MW3112", 2)
        events = self.runner.poll_once()
        self.assertEqual([(event.plc_id, event.result) for event in events], [("PLC-1", "FAIL")])

    def test_repeated_values_do_not_generate_duplicate_events(self):
        self.runner.poll_once()
        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 3)
        self.runner.poll_once()
        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 1)
        first = self.runner.poll_once()
        second = self.runner.poll_once()
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].result, "PASS")
        self.assertEqual(second, [])

    def test_each_plc_rearms_independently(self):
        self.runner.poll_once()
        plc1 = self.runner.adapters["PLC-1"]
        plc2 = self.runner.adapters["PLC-2"]
        plc1.set_value("Result_MW3112", 3)
        self.runner.poll_once()
        plc1.set_value("Result_MW3112", 1)
        self.assertEqual(len(self.runner.poll_once()), 1)

        plc1.set_value("Result_MW3112", 3)
        plc2.set_value("Result_MW3112", 3)
        self.runner.poll_once()
        plc1.set_value("Result_MW3112", 0)
        plc2.set_value("Result_MW3112", 2)
        events = self.runner.poll_once()
        self.assertEqual([(event.plc_id, event.result) for event in events], [("PLC-2", "FAIL")])

        plc1.set_value("Result_MW3112", 3)
        self.runner.poll_once()
        plc1.set_value("Result_MW3112", 2)
        events = self.runner.poll_once()
        self.assertEqual([(event.plc_id, event.result) for event in events], [("PLC-1", "FAIL")])

    def test_in_progress_does_not_generate_event(self):
        self.runner.poll_once()
        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 3)
        self.assertEqual(self.runner.poll_once(), [])

    def test_event_contains_station_and_tag_data(self):
        self.runner.poll_once()
        adapter = self.runner.adapters["PLC-1"]
        adapter.set_value("Coil_Short_MW3008", 125)
        adapter.set_value("Result_MW3112", 3)
        self.assertEqual(self.runner.poll_once(), [])
        adapter.set_value("Result_MW3112", 1)
        events = self.runner.poll_once()
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.plant_id, "BGLIIN")
        self.assertEqual(event.line_id, "20-AMP-MANUAL")
        self.assertEqual(event.station_id, "MIDDLE-TESTING")
        self.assertEqual(event.tag_values["Coil_Short_MW3008"], 125)
        self.assertEqual(event.tag_values["Result_MW3112"], 1)
