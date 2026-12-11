import uuid
from functools import partial
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection, models
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from core.models import PLCTag, ProductionEvent, Station, StationDataColumn, StationDataTable
from core.services.station_tables import (
    MAX_IDENTIFIER_LENGTH,
    StationTableError,
    backfill_station_table,
    build_station_row,
    build_station_table_name,
    build_tag_column_name,
    clear_schema_cache,
    ensure_station_table,
    insert_station_rows,
    validate_identifier,
)
from core.tests.factories import make_event, make_station, ist


def physical_columns(table):
    with connection.cursor() as cursor:
        return [column.name for column in connection.introspection.get_table_description(cursor, table)]


def table_exists(table):
    with connection.cursor() as cursor:
        return table in connection.introspection.table_names(cursor)


def single_column_indexes(table):
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, table)
    return {
        tuple(details["columns"]): bool(details["unique"])
        for details in constraints.values()
        if (details["index"] or details["unique"]) and len(details["columns"]) == 1
    }


def rows(schema):
    return list(schema.model._base_manager.order_by("id").values())


class TableNamingTests(SimpleTestCase):
    def test_readable_deterministic_name_with_station_suffix(self):
        name = build_station_table_name("BGLIIN", "20-AMP-MANUAL", "MIDDLE-TESTING", 7)
        self.assertEqual(name, "production_station_bgliin_20_amp_manual_middle_testing_s7")
        self.assertEqual(name, build_station_table_name("BGLIIN", "20-AMP-MANUAL", "MIDDLE-TESTING", 7))

    def test_colliding_readable_names_get_distinct_tables(self):
        first = build_station_table_name("A-B", "C", "D", 1)
        second = build_station_table_name("A", "B-C", "D", 2)
        self.assertTrue(first.startswith("production_station_a_b_c_d_"))
        self.assertTrue(second.startswith("production_station_a_b_c_d_"))
        self.assertNotEqual(first, second)

    def test_hostile_and_long_input_is_sanitized_and_bounded(self):
        name = build_station_table_name('x"; DROP TABLE core_plant; --', "Línea Ünö " * 20, "Ω", 123456)
        self.assertLessEqual(len(name), MAX_IDENTIFIER_LENGTH)
        self.assertRegex(name, r"^[a-z][a-z0-9_]*_s123456$")
        self.assertNotIn('"', name)
        self.assertNotIn(";", name)

    def test_unsaved_station_cannot_be_named(self):
        with self.assertRaises(StationTableError):
            build_station_table_name("P", "L", "S", None)

    def test_validate_identifier_rejects_unsafe_names(self):
        for unsafe in ("", "1abc", "abc-def", 'abc"def', "Abc", "a" * 64, "abc def"):
            with self.subTest(unsafe=unsafe), self.assertRaises(StationTableError):
                validate_identifier(unsafe)

    def test_tag_columns_use_stable_plc_prefix(self):
        first = build_tag_column_name("PLC_01", "Result_MW3112")
        second = build_tag_column_name("PLC_02", "Result_MW3112")
        self.assertEqual(first, "plc_01__result_mw3112")
        self.assertEqual(second, "plc_02__result_mw3112")

    def test_tag_column_collisions_and_reserved_names_are_resolved(self):
        taken = {"plc_01__a_b"}
        self.assertEqual(build_tag_column_name("PLC_01", "A-B", taken), "plc_01__a_b_2")
        self.assertTrue(build_tag_column_name("1", "x").startswith("c_"))
        long_name = build_tag_column_name("PLC_01", "T" * 200)
        self.assertLessEqual(len(long_name), MAX_IDENTIFIER_LENGTH)
        self.assertEqual(long_name, build_tag_column_name("PLC_01", "T" * 200))


class StationTableTests(TestCase):
    def setUp(self):
        clear_schema_cache()
        self.station = make_station(plcs=("PLC_01", "PLC_02"))

    def test_table_and_registry_are_created(self):
        schema = ensure_station_table(self.station)
        self.assertEqual(
            schema.table_name,
            f"production_station_bgliin_20_amp_manual_middle_testing_s{self.station.pk}",
        )
        self.assertTrue(table_exists(schema.table_name))
        registry = StationDataTable.objects.get(station=self.station)
        self.assertEqual(registry.table_name, schema.table_name)
        self.assertIsNotNone(registry.last_synced_at)

    def test_common_and_tag_columns_are_created(self):
        schema = ensure_station_table(self.station)
        columns = physical_columns(schema.table_name)
        for name in ("id", "event_uuid", "occurred_at", "production_date", "hour_bucket_start",
                     "hour_bucket_end", "plc_id", "production_result", "cycle_start_at",
                     "cycle_time_seconds", "received_at", "tag_values_json",
                     "plc_01__result_mw3112", "plc_01__coil_short_mw3008",
                     "plc_02__result_mw3112", "plc_02__coil_short_mw3008"):
            self.assertIn(name, columns)

    def test_tag_columns_are_typed_from_configuration(self):
        schema = ensure_station_table(self.station)
        column = schema.column_map[("PLC_01", "Coil_Short_MW3008")]
        field = schema.model._meta.get_field(column.attname)
        self.assertIsInstance(field, models.SmallIntegerField)
        self.assertTrue(field.null)

    def test_required_indexes_and_unique_event_uuid_exist(self):
        schema = ensure_station_table(self.station)
        indexes = single_column_indexes(schema.table_name)
        self.assertTrue(indexes.get(("event_uuid",)))
        for column in ("occurred_at", "hour_bucket_start", "production_result"):
            self.assertIn((column,), indexes)

    def test_repeated_sync_does_not_duplicate_tables_or_columns(self):
        first = ensure_station_table(self.station)
        clear_schema_cache()
        second = ensure_station_table(self.station)
        third = ensure_station_table(self.station)
        self.assertEqual(first.table_name, second.table_name)
        self.assertEqual(third.table_name, first.table_name)
        self.assertEqual(StationDataTable.objects.count(), 1)
        self.assertEqual(StationDataColumn.objects.count(), 4)
        self.assertEqual(len(physical_columns(first.table_name)), 16)

    def test_each_station_has_only_its_own_tag_columns(self):
        other = make_station(station_name="Final Testing", plcs=("PLC_09",),
                             tags=(("Result_MW3112", "MW3112", "result"), ("Pull_In_MW422", "MW422", "measurement")))
        mine = physical_columns(ensure_station_table(self.station).table_name)
        theirs = physical_columns(ensure_station_table(other).table_name)
        self.assertNotIn("plc_09__pull_in_mw422", mine)
        self.assertIn("plc_09__pull_in_mw422", theirs)
        self.assertNotIn("plc_01__coil_short_mw3008", theirs)

    def test_adding_tags_keeps_historical_rows_and_values(self):
        schema = ensure_station_table(self.station)
        event_uuid = uuid.uuid4()
        insert_station_rows(schema, [build_station_row(
            schema, event_uuid=event_uuid, occurred_at=timezone.now(), plc_code="PLC_01",
            result="PASS", tag_values={"Result_MW3112": 1, "Coil_Short_MW3008": 125},
        )])
        plc = self.station.plcs.get(plc_id="PLC_01")
        PLCTag.objects.create(plc=plc, name="Pull_In_MW422", address="MW422")
        extended = ensure_station_table(self.station)
        self.assertIn("plc_01__pull_in_mw422", physical_columns(extended.table_name))
        [row] = rows(extended)
        values = {column.column_name: row[column.attname] for column in extended.columns}
        self.assertEqual(values["plc_01__coil_short_mw3008"], 125)
        self.assertIsNone(values["plc_01__pull_in_mw422"])
        self.assertEqual(row["event_uuid"], event_uuid)

    def test_deactivated_tags_keep_their_columns_and_history(self):
        schema = ensure_station_table(self.station)
        insert_station_rows(schema, [build_station_row(
            schema, event_uuid=uuid.uuid4(), occurred_at=timezone.now(), plc_code="PLC_02",
            result="FAIL", tag_values={"Result_MW3112": 2, "Coil_Short_MW3008": 99},
        )])
        PLCTag.objects.filter(plc__plc_id="PLC_02", name="Coil_Short_MW3008").update(is_active=False)
        self.station.plcs.filter(plc_id="PLC_01").update(is_active=False)
        updated = ensure_station_table(self.station)
        self.assertIn("plc_02__coil_short_mw3008", physical_columns(updated.table_name))
        registry = {column.column_name: column.is_active for column in StationDataColumn.objects.all()}
        self.assertFalse(registry["plc_02__coil_short_mw3008"])
        self.assertFalse(registry["plc_01__result_mw3112"])
        self.assertTrue(registry["plc_02__result_mw3112"])
        [row] = rows(updated)
        column = updated.column_map[("PLC_02", "Coil_Short_MW3008")]
        self.assertEqual(row[column.attname], 99)

    def test_reactivated_tag_reuses_its_original_column(self):
        ensure_station_table(self.station)
        PLCTag.objects.filter(plc__plc_id="PLC_01", name="Coil_Short_MW3008").update(is_active=False)
        ensure_station_table(self.station)
        plc = self.station.plcs.get(plc_id="PLC_01")
        PLCTag.objects.create(plc=plc, name="Coil_Short_MW3008", address="MW3008")
        schema = ensure_station_table(self.station)
        names = list(StationDataColumn.objects.filter(tag_name="Coil_Short_MW3008", plc=plc).values_list("column_name", "is_active"))
        self.assertEqual(names, [("plc_01__coil_short_mw3008", True)])
        self.assertEqual(len([c for c in physical_columns(schema.table_name) if "coil_short" in c]), 2)

    def test_duplicate_event_uuid_is_ignored(self):
        schema = ensure_station_table(self.station)
        event_uuid = uuid.uuid4()
        row = partial(build_station_row, schema, event_uuid=event_uuid, occurred_at=timezone.now(), plc_code="PLC_01",
                      result="PASS", tag_values={"Result_MW3112": 1})
        insert_station_rows(schema, [row()])
        insert_station_rows(schema, [row()])
        self.assertEqual(len(rows(schema)), 1)

    def test_out_of_range_tag_values_stay_in_json_only(self):
        schema = ensure_station_table(self.station)
        insert_station_rows(schema, [build_station_row(
            schema, event_uuid=uuid.uuid4(), occurred_at=timezone.now(), plc_code="PLC_01",
            result="PASS", tag_values={"Result_MW3112": 1, "Coil_Short_MW3008": 99999, "Unknown": 4},
        )])
        [row] = rows(schema)
        column = schema.column_map[("PLC_01", "Coil_Short_MW3008")]
        self.assertIsNone(row[column.attname])
        self.assertEqual(row["tag_values_json"]["Coil_Short_MW3008"], 99999)
        self.assertEqual(row["tag_values_json"]["Unknown"], 4)

    def test_existing_table_without_registry_is_adopted_without_data_loss(self):
        schema = ensure_station_table(self.station)
        insert_station_rows(schema, [build_station_row(
            schema, event_uuid=uuid.uuid4(), occurred_at=timezone.now(), plc_code="PLC_01",
            result="PASS", tag_values={"Result_MW3112": 1, "Coil_Short_MW3008": 7},
        )])
        StationDataColumn.objects.all().delete()
        StationDataTable.objects.all().delete()
        clear_schema_cache()
        adopted = ensure_station_table(self.station)
        self.assertEqual(adopted.table_name, schema.table_name)
        self.assertEqual(len(rows(adopted)), 1)

    def test_unexpected_existing_table_is_not_modified(self):
        name = build_station_table_name("BGLIIN", "20-AMP-MANUAL", "MIDDLE-TESTING", self.station.pk)
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE TABLE {connection.ops.quote_name(name)} (id integer PRIMARY KEY)")
        with self.assertRaises(StationTableError):
            ensure_station_table(self.station)
        self.assertEqual(physical_columns(name), ["id"])

    def test_backfill_copies_ledger_events_once(self):
        make_event(self.station, ist(2026, 12, 2, 10, 15), cycle_time=12.5,
                   tag_values={"Result_MW3112": 1, "Coil_Short_MW3008": 120})
        make_event(self.station, ist(2026, 12, 2, 11, 5), result="FAIL", plc_code="PLC_02")
        self.assertEqual(backfill_station_table(self.station), 2)
        self.assertEqual(backfill_station_table(self.station), 2)
        schema = ensure_station_table(self.station)
        stored = rows(schema)
        self.assertEqual(len(stored), 2)
        self.assertEqual({row["production_result"] for row in stored}, {"PASS", "FAIL"})
        first = min(stored, key=lambda row: row["occurred_at"])
        self.assertEqual(first["cycle_time_seconds"], 12.5)
        self.assertEqual(first["hour_bucket_start"], ist(2026, 12, 2, 10))

    def test_management_command_reports_failures_cleanly(self):
        from django.core.management.base import CommandError
        from django.db import DatabaseError
        from unittest.mock import patch

        with patch("core.management.commands.sync_station_tables.ensure_station_table",
                   side_effect=DatabaseError("disk I/O error")):
            with self.assertRaisesMessage(CommandError, "database error: disk I/O error"):
                call_command("sync_station_tables", stdout=StringIO())
        name = build_station_table_name("BGLIIN", "20-AMP-MANUAL", "MIDDLE-TESTING", self.station.pk)
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE TABLE {connection.ops.quote_name(name)} (id integer PRIMARY KEY)")
        with self.assertRaisesMessage(CommandError, "missing required columns"):
            call_command("sync_station_tables", stdout=StringIO())

    def test_management_command_syncs_and_backfills(self):
        make_event(self.station, ist(2026, 12, 2, 9, 0))
        output = StringIO()
        call_command("sync_station_tables", "--backfill", stdout=output)
        self.assertIn(f"production_station_bgliin_20_amp_manual_middle_testing_s{self.station.pk}", output.getvalue())
        self.assertIn("backfilled from 1 ledger event", output.getvalue())


class StationTableAutomationTests(APITestCase):
    def setUp(self):
        clear_schema_cache()
        self.admin = User.objects.create_superuser("root", "root@example.com", "pw")
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_creating_a_station_creates_its_table(self):
        line_station = make_station(station_name="Seed")
        response = self.client.post("/api/v1/config/stations/", {
            "line_id": line_station.production_line.pk, "name": "Final Testing",
            "ideal_cycle_time_seconds": "9.5",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        station = Station.objects.get(pk=response.data["id"])
        self.assertEqual(response.data["table_name"], station.data_table.table_name)
        self.assertEqual(response.data["ideal_cycle_time_seconds"], 9.5)
        self.assertTrue(table_exists(station.data_table.table_name))

    def test_collector_build_prepares_station_tables(self):
        from collector.services.collector_service import build_station_collectors

        station = make_station()
        build_station_collectors(plc_mode="mock")
        self.assertTrue(table_exists(StationDataTable.objects.get(station=station).table_name))

    def test_historical_events_survive_station_deactivation(self):
        station = make_station()
        schema = ensure_station_table(station)
        insert_station_rows(schema, [build_station_row(
            schema, event_uuid=uuid.uuid4(), occurred_at=timezone.now(), plc_code="PLC_01",
            result="PASS", tag_values={"Result_MW3112": 1},
        )])
        Station.objects.filter(pk=station.pk).update(is_active=False)
        call_command("sync_station_tables", "--include-inactive", stdout=StringIO())
        self.assertTrue(table_exists(schema.table_name))
        self.assertEqual(len(rows(schema)), 1)
        self.assertEqual(ProductionEvent.objects.count(), 0)
