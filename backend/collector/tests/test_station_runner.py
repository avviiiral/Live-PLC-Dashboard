from django.test import SimpleTestCase

from collector.services.station_runner import StationRunner


def make_configuration():
    tags = [
        {"name": "Coil_Short_MW3008", "address": "MW3008"},
        {"name": "Result_MW3112", "address": "MW3112"},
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
                "result_mapping": {
                    "0": "NOTHING",
                    "1": "PASS",
                    "2": "FAIL",
                    "3": "IN_PROGRESS",
                },
            },
            "plcs": [
                {
                    "plc_id": "PLC-1",
                    "name": "Mock PLC 1",
                    "tags": tags,
                },
                {
                    "plc_id": "PLC-2",
                    "name": "Mock PLC 2",
                    "tags": tags,
                },
            ],
        },
    )


class StationRunnerTests(SimpleTestCase):

    def setUp(self):
        plant, line, station = make_configuration()
        self.runner = StationRunner(plant, line, station)

    def tearDown(self):
        self.runner.disconnect_all()

    def test_first_poll_arms_both_plcs_at_zero(self):
        events = self.runner.poll_once()

        self.assertEqual(events, [])
        self.assertTrue(self.runner.adapters["PLC-1"].is_connected)
        self.assertTrue(self.runner.adapters["PLC-2"].is_connected)

    def test_both_plcs_generate_independent_events(self):
        self.runner.poll_once()

        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 1)
        self.runner.adapters["PLC-2"].set_value("Result_MW3112", 2)

        events = self.runner.poll_once()

        self.assertEqual(len(events), 2)

        results = {
            event.plc_id: event.result
            for event in events
        }

        self.assertEqual(results["PLC-1"], "PASS")
        self.assertEqual(results["PLC-2"], "FAIL")

    def test_repeated_values_do_not_generate_duplicate_events(self):
        self.runner.poll_once()

        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 1)

        first_poll = self.runner.poll_once()
        second_poll = self.runner.poll_once()

        self.assertEqual(len(first_poll), 1)
        self.assertEqual(first_poll[0].result, "PASS")
        self.assertEqual(second_poll, [])

    def test_each_plc_rearms_independently(self):
        self.runner.poll_once()

        plc1 = self.runner.adapters["PLC-1"]
        plc2 = self.runner.adapters["PLC-2"]

        plc1.set_value("Result_MW3112", 1)
        self.runner.poll_once()

        plc1.set_value("Result_MW3112", 0)
        plc2.set_value("Result_MW3112", 2)

        events = self.runner.poll_once()

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].plc_id, "PLC-2")
        self.assertEqual(events[0].result, "FAIL")

        plc1.set_value("Result_MW3112", 2)

        events = self.runner.poll_once()

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].plc_id, "PLC-1")
        self.assertEqual(events[0].result, "FAIL")

    def test_in_progress_does_not_generate_event(self):
        self.runner.poll_once()

        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 3)

        events = self.runner.poll_once()

        self.assertEqual(events, [])

    def test_event_contains_station_and_tag_data(self):
        self.runner.poll_once()

        self.runner.adapters["PLC-1"].set_value("Coil_Short_MW3008", 125)
        self.runner.adapters["PLC-1"].set_value("Result_MW3112", 1)

        events = self.runner.poll_once()

        self.assertEqual(len(events), 1)

        event = events[0]
        self.assertEqual(event.plant_id, "BGLIIN")
        self.assertEqual(event.line_id, "20-AMP-MANUAL")
        self.assertEqual(event.station_id, "MIDDLE-TESTING")
        self.assertEqual(event.tag_values["Coil_Short_MW3008"], 125)
        self.assertEqual(event.tag_values["Result_MW3112"], 1)

