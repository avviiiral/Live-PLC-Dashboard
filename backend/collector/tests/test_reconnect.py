from django.test import SimpleTestCase

from collector.services.station_runner import StationRunner


class FakeClock:
    def __init__(self):
        self.current = 100.0

    def __call__(self):
        return self.current

    def advance(self, seconds):
        self.current += seconds


class ControlledAdapter:
    def __init__(self, config):
        self.plc_id = config["plc_id"]
        self.connected = False
        self.fail_connect = False
        self.fail_read = False
        self.connect_count = 0

    @property
    def is_connected(self):
        return self.connected

    def connect(self):
        self.connect_count += 1
        if self.fail_connect:
            raise ConnectionError("Simulated connection failure.")
        self.connected = True

    def disconnect(self):
        self.connected = False

    def read_all(self):
        if not self.connected:
            raise ConnectionError("Disconnected.")
        if self.fail_read:
            raise ConnectionError("Simulated read failure.")
        return {"Result_MW3112": 0}


def make_configuration():
    tags = [
        {"name": "Result_MW3112", "address": "MW3112"},
    ]

    return (
        {"plant_id": "TEST-PLANT"},
        {"line_id": "TEST-LINE"},
        {
            "station_id": "TEST-STATION",
            "polling_interval_ms": 1000,
            "reconnect_interval_ms": 3000,
            "event_detection": {
                "trigger_tag": "Result_MW3112",
                "active_values": [1, 2],
                "rearm_value": 0,
                "result_mapping": {
                    "1": "PASS",
                    "2": "FAIL",
                },
            },
            "plcs": [
                {"plc_id": "PLC-1", "tags": tags},
                {"plc_id": "PLC-2", "tags": tags},
            ],
        },
    )


class ReconnectTests(SimpleTestCase):

    def setUp(self):
        self.clock = FakeClock()
        self.created_adapters = {}

        def factory(config):
            adapter = ControlledAdapter(config)
            self.created_adapters[config["plc_id"]] = adapter
            return adapter

        plant, line, station = make_configuration()

        self.runner = StationRunner(
            plant,
            line,
            station,
            adapter_factory=factory,
            clock=self.clock,
        )

    def tearDown(self):
        self.runner.disconnect_all()

    def test_failed_plc_waits_for_reconnect_interval(self):
        plc1 = self.created_adapters["PLC-1"]
        plc1.fail_connect = True

        self.runner.poll_once()
        self.assertEqual(plc1.connect_count, 1)

        self.runner.poll_once()
        self.assertEqual(plc1.connect_count, 1)

        self.clock.advance(2.9)
        self.runner.poll_once()
        self.assertEqual(plc1.connect_count, 1)

        self.clock.advance(0.1)
        self.runner.poll_once()
        self.assertEqual(plc1.connect_count, 2)

    def test_other_plc_continues_during_connection_failure(self):
        plc1 = self.created_adapters["PLC-1"]
        plc2 = self.created_adapters["PLC-2"]

        plc1.fail_connect = True

        self.runner.poll_once()

        self.assertFalse(plc1.is_connected)
        self.assertTrue(plc2.is_connected)
        self.assertEqual(plc2.connect_count, 1)

    def test_read_failure_triggers_reconnect_delay(self):
        plc1 = self.created_adapters["PLC-1"]

        self.runner.poll_once()
        self.assertTrue(plc1.is_connected)

        plc1.fail_read = True
        self.runner.poll_once()

        self.assertFalse(plc1.is_connected)
        self.assertEqual(plc1.connect_count, 1)

        plc1.fail_read = False
        self.runner.poll_once()

        self.assertEqual(plc1.connect_count, 1)

        self.clock.advance(3.0)
        self.runner.poll_once()

        self.assertEqual(plc1.connect_count, 2)
        self.assertTrue(plc1.is_connected)

    def test_successful_reconnection_clears_error(self):
        plc1 = self.created_adapters["PLC-1"]
        plc1.fail_connect = True

        self.runner.poll_once()
        self.assertIn("PLC-1", self.runner.last_errors)

        plc1.fail_connect = False
        self.clock.advance(3.0)
        self.runner.poll_once()

        self.assertNotIn("PLC-1", self.runner.last_errors)
        self.assertTrue(plc1.is_connected)
