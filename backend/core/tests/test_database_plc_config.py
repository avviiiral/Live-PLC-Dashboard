from django.test import TestCase

from collector.services.collector_service import build_station_collectors
from core.models import Plant, ProductionLine, Station, PLCDevice, PLCTag
from core.services.database_plc_config import load_database_plc_config


class DatabasePLCConfigurationTests(TestCase):
    def setUp(self):
        plant = Plant.objects.create(plant_id="P1", name="Plant")
        line = ProductionLine.objects.create(plant=plant, line_id="L1", name="Line")
        self.station = Station.objects.create(
            production_line=line, station_id="S1", name="Station",
            event_detection_config={
                "trigger_tag": "Result_MW3112", "active_values": [1, 2],
                "rearm_value": 0, "result_mapping": {"1": "PASS", "2": "FAIL"},
            },
        )
        self.plc = PLCDevice.objects.create(
            station=self.station, plc_id="PLC1", name="PLC 1",
            ip_address="192.168.0.1",
        )
        PLCTag.objects.create(
            plc=self.plc, name="Result_MW3112", address="MW3112", role="result"
        )
        PLCTag.objects.create(
            plc=self.plc, name="Coil_Short_MW3008", address="MW3008"
        )

    def test_loader_uses_only_active_database_records(self):
        self.station.tag_state_mapping = {"0": "NOT_TESTED", "1": "PASS", "2": "FAIL"}
        self.station.save(update_fields=["tag_state_mapping"])
        config = load_database_plc_config()
        station_config = config["plants"][0]["lines"][0]["stations"][0]
        self.assertEqual(station_config["plcs"][0]["ip_address"], "192.168.0.1")
        self.assertEqual(station_config["tag_state_mapping"], self.station.tag_state_mapping)
        self.plc.tags.filter(name="Coil_Short_MW3008").update(is_active=False)
        config = load_database_plc_config()
        names = [tag["name"] for tag in config["plants"][0]["lines"][0]["stations"][0]["plcs"][0]["tags"]]
        self.assertEqual(names, ["Result_MW3112"])

    def test_collector_builder_defaults_to_database(self):
        collectors = build_station_collectors(plc_mode="mock")
        self.assertEqual(len(collectors), 1)
        self.assertIn("PLC1", collectors[0].runner.adapters)
