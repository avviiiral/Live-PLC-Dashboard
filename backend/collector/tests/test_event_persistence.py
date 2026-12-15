import uuid
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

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
from core.services.station_tables import clear_schema_cache, ensure_station_table


class EventFixture(TestCase):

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


class EventPersistenceTests(EventFixture):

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

    def test_failure_tag_configuration_is_snapshotted_from_emitting_plc(self):
        self.station.event_detection_config = {
            "trigger_tag": "Result_MW3112",
            "result_mapping": {"1": "PASS", "2": "FAIL"},
            "measurement_result_mapping": {
                "0": "NOT_TESTED", "1": "PASS", "2": "FAIL",
            },
        }
        self.station.save(update_fields=["event_detection_config"])
        measurement = PLCTag.objects.create(
            plc=self.plc,
            name="Measurement_One",
            address="MW3008",
            role=PLCTag.TagRole.MEASUREMENT,
            include_in_failure_analysis=True,
            state_mapping={},
        )
        excluded = PLCTag.objects.create(
            plc=self.plc,
            name="Diagnostic_Only",
            address="MW3010",
            role=PLCTag.TagRole.MEASUREMENT,
            include_in_failure_analysis=False,
            state_mapping={},
        )
        saved, created = save_production_event(self.make_event(
            result="FAIL",
            tag_values={"Result_MW3112": 2, "Measurement_One": 4, "Diagnostic_Only": 1},
        ))
        self.assertTrue(created)
        self.assertEqual(saved.failure_tag_config_snapshot, {
            "_meta": {
                "measurement_result_mapping": {
                    "0": "NOT_TESTED", "1": "PASS", "2": "FAIL",
                }
            },
            "Result_MW3112": {
                "role": PLCTag.TagRole.RESULT, "include": False,
                "state_mapping": {"1": "PASS", "2": "FAIL"},
            },
            "Measurement_One": {
                "role": PLCTag.TagRole.MEASUREMENT,
                "include": True, "state_mapping": {},
            },
            "Diagnostic_Only": {
                "role": PLCTag.TagRole.MEASUREMENT,
                "include": False, "state_mapping": {},
            },
        })
        measurement.state_mapping = {"4": "PASS"}
        measurement.save(update_fields=["state_mapping"])
        saved.refresh_from_db()
        self.assertEqual(
            saved.failure_tag_config_snapshot["Measurement_One"]["state_mapping"],
            {},
        )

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



class DualPersistenceTests(EventFixture):
    """Ledger + per-station table writes share one transaction and one UUID."""

    def setUp(self):
        super().setUp()
        clear_schema_cache()

    def station_rows(self):
        schema = ensure_station_table(self.station)
        return schema, list(schema.model._base_manager.order_by("id").values())

    def test_event_is_written_to_ledger_and_station_table(self):
        occurred = datetime(2026, 12, 2, 10, 59, 59, tzinfo=ZoneInfo("Asia/Kolkata"))
        event = self.make_event(
            occurred_at=occurred, cycle_start_at=occurred - timedelta(seconds=12.5),
            cycle_time_seconds=12.5,
        )
        saved, created = save_production_event(event)
        schema, rows = self.station_rows()
        self.assertTrue(created)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["event_uuid"], saved.event_uuid)
        self.assertEqual(row["production_result"], "PASS")
        self.assertEqual(row["plc_id"], "TEST-PLC")
        self.assertEqual(row["cycle_time_seconds"], 12.5)
        self.assertEqual(row["tag_values_json"], event.tag_values)
        self.assertEqual(row[schema.column_map[("TEST-PLC", "Result_MW3112")].attname], 1)
        self.assertEqual(saved.cycle_time_seconds, 12.5)
        self.assertEqual(saved.cycle_start_at, occurred - timedelta(seconds=12.5))
        for record in (row, saved.__dict__):
            self.assertEqual(record["production_date"].isoformat(), "2026-12-02")
            self.assertEqual(record["hour_bucket_start"], datetime(2026, 12, 2, 10, tzinfo=ZoneInfo("Asia/Kolkata")))
            self.assertEqual(record["hour_bucket_end"], datetime(2026, 12, 2, 11, tzinfo=ZoneInfo("Asia/Kolkata")))

    def test_retried_event_is_not_duplicated_in_either_destination(self):
        event = self.make_event(event_uuid=uuid.uuid4())
        save_production_event(event)
        save_production_event(event)
        save_production_event(self.make_event(event_uuid=event.event_uuid))
        _, rows = self.station_rows()
        self.assertEqual(ProductionEvent.objects.count(), 1)
        self.assertEqual(len(rows), 1)

    def test_station_table_failure_rolls_back_the_ledger_write(self):
        event = self.make_event()
        with patch("collector.services.event_persistence.insert_station_rows", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                save_production_event(event)
        self.assertEqual(ProductionEvent.objects.count(), 0)
        _, rows = self.station_rows()
        self.assertEqual(rows, [])

        saved, created = save_production_event(event)
        _, rows = self.station_rows()
        self.assertTrue(created)
        self.assertEqual(ProductionEvent.objects.count(), 1)
        self.assertEqual([row["event_uuid"] for row in rows], [saved.event_uuid])

    def test_retry_completes_a_missing_station_row(self):
        event = self.make_event()
        ProductionEvent.objects.create(
            event_uuid=event.event_uuid, plant=self.plant, production_line=self.line,
            station=self.station, plc=self.plc, result="PASS", occurred_at=event.occurred_at,
            tag_values=event.tag_values,
        )
        saved, created = save_production_event(event)
        _, rows = self.station_rows()
        self.assertFalse(created)
        self.assertEqual([row["event_uuid"] for row in rows], [saved.event_uuid])

    def test_incomplete_cycle_time_is_stored_as_null(self):
        saved, _ = save_production_event(self.make_event(cycle_time_seconds=None))
        _, rows = self.station_rows()
        self.assertIsNone(saved.cycle_time_seconds)
        self.assertIsNone(rows[0]["cycle_time_seconds"])

    def test_new_tag_reaches_station_table_after_configuration_change(self):
        save_production_event(self.make_event())
        PLCTag.objects.create(plc=self.plc, name="Coil_Short_MW3008", address="MW3008")
        save_production_event(self.make_event(tag_values={"Result_MW3112": 2, "Coil_Short_MW3008": 77}, result="FAIL"))
        schema, rows = self.station_rows()
        column = schema.column_map[("TEST-PLC", "Coil_Short_MW3008")].attname
        self.assertEqual([row[column] for row in rows], [None, 77])
