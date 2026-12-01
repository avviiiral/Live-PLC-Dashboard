import uuid

from django.test import TestCase

from core.models import (
    Plant,
    ProductionLine,
    Station,
    PLCDevice,
    PLCTag,
    ProductionEvent,
)
from collector.services.station_runner import DetectedProductionEvent
from collector.services.event_persistence import (
    EventPersistenceError,
    save_production_event,
)


class EventPersistenceTests(TestCase):

    def setUp(self):
        self.plant = Plant.objects.create(
            plant_id="TEST-PLANT",
            name="Test Plant",
        )
        self.line = ProductionLine.objects.create(
            plant=self.plant,
            line_id="TEST-LINE",
            name="Test Line",
        )
        self.station = Station.objects.create(
            production_line=self.line,
            station_id="TEST-STATION",
            name="Test Station",
        )
        self.plc = PLCDevice.objects.create(
            station=self.station,
            plc_id="TEST-PLC",
            name="Test PLC",
            ip_address="127.0.0.1",
        )
        PLCTag.objects.create(
            plc=self.plc,
            name="Result_MW3112",
            address="MW3112",
            role=PLCTag.TagRole.RESULT,
        )

    def make_event(self, **overrides):
        values = {
            "plant_id": "TEST-PLANT",
            "line_id": "TEST-LINE",
            "station_id": "TEST-STATION",
            "plc_id": "TEST-PLC",
            "result": "PASS",
            "raw_result_value": 1,
            "tag_values": {
                "Result_MW3112": 1,
                "Coil_Short_MW3008": 125,
            },
        }
        values.update(overrides)
        return DetectedProductionEvent(**values)

    def test_event_is_saved(self):
        event = self.make_event()

        saved, created = save_production_event(event)

        self.assertTrue(created)
        self.assertEqual(saved.result, "PASS")
        self.assertEqual(saved.plant, self.plant)
        self.assertEqual(saved.production_line, self.line)
        self.assertEqual(saved.station, self.station)
        self.assertEqual(saved.plc, self.plc)
        self.assertEqual(saved.tag_values["Result_MW3112"], 1)

    def test_duplicate_uuid_does_not_create_duplicate_event(self):
        event_uuid = uuid.uuid4()

        first = self.make_event(event_uuid=event_uuid)
        second = self.make_event(event_uuid=event_uuid)

        first_saved, first_created = save_production_event(first)
        second_saved, second_created = save_production_event(second)

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first_saved.pk, second_saved.pk)
        self.assertEqual(ProductionEvent.objects.count(), 1)

    def test_fail_event_is_saved(self):
        event = self.make_event(
            result="FAIL",
            raw_result_value=2,
            tag_values={"Result_MW3112": 2},
        )

        saved, created = save_production_event(event)

        self.assertTrue(created)
        self.assertEqual(saved.result, "FAIL")

    def test_unknown_plc_is_rejected(self):
        event = self.make_event(plc_id="UNKNOWN-PLC")

        with self.assertRaises(EventPersistenceError):
            save_production_event(event)

        self.assertEqual(ProductionEvent.objects.count(), 0)

    def test_inconsistent_hierarchy_is_rejected(self):
        other_plant = Plant.objects.create(
            plant_id="OTHER-PLANT",
            name="Other Plant",
        )

        event = self.make_event(plant_id=other_plant.plant_id)

        with self.assertRaises(EventPersistenceError):
            save_production_event(event)

        self.assertEqual(ProductionEvent.objects.count(), 0)

    def test_unsupported_result_is_rejected(self):
        event = self.make_event(result="IN_PROGRESS")

        with self.assertRaises(EventPersistenceError):
            save_production_event(event)

        self.assertEqual(ProductionEvent.objects.count(), 0)
