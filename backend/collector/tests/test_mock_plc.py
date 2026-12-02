from django.test import SimpleTestCase

from collector.adapters.mock_plc import MockPLCAdapter


def make_plc_config(plc_id: str) -> dict:
    return {
        "plc_id": plc_id,
        "name": f"Mock {plc_id}",
        "tags": [
            {"name": "Result_MW3112", "address": "MW3112"},
            {"name": "Coil_Short_MW3008", "address": "MW3008"},
        ],
    }


class MockPLCAdapterTests(SimpleTestCase):

    def setUp(self):
        self.plc1 = MockPLCAdapter(make_plc_config("PLC-1"))
        self.plc2 = MockPLCAdapter(make_plc_config("PLC-2"))

    def test_initial_values_are_zero(self):
        self.plc1.connect()

        values = self.plc1.read_all()

        self.assertEqual(values["Result_MW3112"], 0)
        self.assertEqual(values["Coil_Short_MW3008"], 0)

    def test_adapter_requires_connection_before_reading(self):
        with self.assertRaises(ConnectionError):
            self.plc1.read_all()

    def test_connect_and_disconnect(self):
        self.plc1.connect()
        self.assertTrue(self.plc1.is_connected)

        self.plc1.disconnect()
        self.assertFalse(self.plc1.is_connected)

        with self.assertRaises(ConnectionError):
            self.plc1.read_all()

    def test_simulated_value_can_be_changed(self):
        self.plc1.connect()
        self.plc1.set_value("Result_MW3112", 1)

        self.assertEqual(self.plc1.read_all()["Result_MW3112"], 1)

    def test_plc_instances_have_independent_memory(self):
        self.plc1.connect()
        self.plc2.connect()

        self.plc1.set_value("Result_MW3112", 1)

        self.assertEqual(self.plc1.read_all()["Result_MW3112"], 1)
        self.assertEqual(self.plc2.read_all()["Result_MW3112"], 0)

    def test_unknown_tag_is_rejected(self):
        with self.assertRaises(KeyError):
            self.plc1.set_value("UNKNOWN_TAG", 1)

    def test_invalid_values_are_rejected(self):
        with self.assertRaises(TypeError):
            self.plc1.set_value("Result_MW3112", True)

        with self.assertRaises(ValueError):
            self.plc1.set_value("Result_MW3112", 40000)

    def test_read_snapshot_cannot_modify_internal_memory(self):
        self.plc1.connect()

        snapshot = self.plc1.read_all()
        snapshot["Result_MW3112"] = 2

        self.assertEqual(self.plc1.read_all()["Result_MW3112"], 0)
