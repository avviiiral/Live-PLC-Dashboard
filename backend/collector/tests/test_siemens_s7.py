from django.test import SimpleTestCase

from snap7 import Area

from collector.adapters.siemens_s7 import SiemensS7Adapter


def make_plc_config():
    return {
        "plc_id": "PLC-1",
        "name": "Test Siemens PLC",
        "ip_address": "192.0.2.10",
        "rack": 0,
        "slot": 1,
        "tags": [
            {
                "name": "Coil_Short_MW3008",
                "address": "MW3008",
                "data_type": "int16",
            },
            {
                "name": "Result_MW3112",
                "address": "MW3112",
                "data_type": "int16",
            },
        ],
    }


class FakeSnap7Client:

    def __init__(self):
        self.connected = False
        self.connect_args = None
        self.read_calls = []
        self.memory = {
            3008: bytearray([0, 125]),
            3112: bytearray([0, 1]),
        }

    def connect(self, ip, rack, slot):
        self.connect_args = (ip, rack, slot)
        self.connected = True

    def disconnect(self):
        self.connected = False

    def get_connected(self):
        return self.connected

    def read_area(self, area, db_number, start, size):
        self.read_calls.append((area, db_number, start, size))
        return self.memory[start]


class SiemensS7AdapterTests(SimpleTestCase):

    def setUp(self):
        self.fake_client = FakeSnap7Client()

        self.adapter = SiemensS7Adapter(
            make_plc_config(),
            client_factory=lambda: self.fake_client,
        )

    def test_initially_disconnected(self):
        self.assertFalse(self.adapter.is_connected)

    def test_connect_uses_configured_ip_rack_and_slot(self):
        self.adapter.connect()

        self.assertTrue(self.adapter.is_connected)
        self.assertEqual(
            self.fake_client.connect_args,
            ("192.0.2.10", 0, 1),
        )

    def test_read_requires_connection(self):
        with self.assertRaises(ConnectionError):
            self.adapter.read_all()

    def test_reads_marker_memory_as_signed_int16(self):
        self.adapter.connect()

        values = self.adapter.read_all()

        self.assertEqual(values["Coil_Short_MW3008"], 125)
        self.assertEqual(values["Result_MW3112"], 1)

        self.assertEqual(
            self.fake_client.read_calls,
            [
                (Area.MK, 0, 3008, 2),
                (Area.MK, 0, 3112, 2),
            ],
        )

    def test_result_and_measurement_reads_are_separate(self):
        self.adapter.connect()

        result = self.adapter.read_tag("Result_MW3112")
        measurements = self.adapter.read_measurements("Result_MW3112")

        self.assertEqual(result, 1)
        self.assertEqual(measurements, {"Coil_Short_MW3008": 125})
        self.assertEqual(
            self.fake_client.read_calls,
            [(Area.MK, 0, 3112, 2), (Area.MK, 0, 3008, 2)],
        )

    def test_negative_signed_int16_is_decoded_correctly(self):
        self.fake_client.memory[3008] = bytearray([255, 254])
        self.adapter.connect()

        values = self.adapter.read_all()

        self.assertEqual(values["Coil_Short_MW3008"], -2)

    def test_disconnect_closes_connection(self):
        self.adapter.connect()
        self.adapter.disconnect()

        self.assertFalse(self.adapter.is_connected)

    def test_unsupported_address_is_rejected(self):
        config = make_plc_config()
        config["tags"][0]["address"] = "DB1.DBW0"

        with self.assertRaises(ValueError):
            SiemensS7Adapter(config, client_factory=FakeSnap7Client)

    def test_odd_marker_offset_is_rejected(self):
        config = make_plc_config()
        config["tags"][0]["address"] = "MW3009"

        with self.assertRaises(ValueError):
            SiemensS7Adapter(config, client_factory=FakeSnap7Client)

    def test_unsupported_data_type_is_rejected(self):
        config = make_plc_config()
        config["tags"][0]["data_type"] = "float32"

        with self.assertRaises(ValueError):
            SiemensS7Adapter(config, client_factory=FakeSnap7Client)
