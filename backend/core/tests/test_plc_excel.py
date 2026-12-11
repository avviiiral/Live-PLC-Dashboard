from io import BytesIO
import json

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook
from rest_framework.test import APIClient, APITestCase

from core.models import Plant, ProductionLine, Station, PLCDevice, PLCTag, ProductionEvent


def make_workbook(plc_rows, include_failure_column=False, include_mapping_column=False):
    workbook = Workbook()
    sheet = workbook.worksheets[0]  # the default (active) sheet of a new workbook
    sheet.title = "PLC_Tags"
    headers = ["PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
               "Tag_Name", "Address", "Data_Type", "Role"]
    if include_failure_column or include_mapping_column:
        headers.append("Include_In_Failure_Analysis")
    if include_mapping_column:
        headers.append("State_Mapping_JSON")
    sheet.append(headers)
    for row in plc_rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return SimpleUploadedFile(
        "plc_configuration.xlsx", output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


class PLCImportAPITests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("root", "root@example.com", "test-password")
        self.user = User.objects.create_user("operator", password="test-password")
        plant = Plant.objects.create(plant_id="P1", name="Plant 1")
        line = ProductionLine.objects.create(plant=plant, line_id="L1", name="Line 1")
        self.station = Station.objects.create(
            production_line=line, station_id="S1", name="Station 1",
            event_detection_config={
                "trigger_tag": "Result_MW3112", "active_values": [1, 2],
                "rearm_value": 0, "result_mapping": {"1": "PASS", "2": "FAIL"},
            },
        )
        self.client = APIClient()
        self.rows = [
            ["PLC_1", "PLC One", "192.168.0.1", "siemens_s7", 0, 1, "Result_MW3112", "MW3112", "int16", "result"],
            ["PLC_1", "PLC One", "192.168.0.1", "siemens_s7", 0, 1, "Coil_Short_MW3008", "MW3008", "int16", "measurement"],
        ]

    def _login(self, user):
        self.client.force_authenticate(user=user)

    def test_non_superuser_cannot_preview(self):
        self._login(self.user)
        response = self.client.post("/api/v1/config/plc-import/preview/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.assertEqual(response.status_code, 403)

    def test_superuser_preview_and_confirm(self):
        self._login(self.admin)
        response = self.client.post("/api/v1/config/plc-import/preview/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["plc_count"], 1)
        self.assertEqual(response.data["tag_count"], 2)
        response = self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        plc = PLCDevice.objects.get(station=self.station, plc_id="PLC_1")
        self.assertEqual(plc.tags.filter(is_active=True).count(), 2)

    def test_import_persists_failure_analysis_flag(self):
        self._login(self.admin)
        rows = [
            [*self.rows[0], False],
            [*self.rows[1], True],
            ["PLC_1", "PLC One", "192.168.0.1", "siemens_s7", 0, 1,
             "Diode_Test_MW5026", "MW5026", "int16", "measurement", False],
        ]
        response = self.client.post(
            "/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(rows, include_failure_column=True)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200, response.data)
        tag = PLCTag.objects.get(plc__plc_id="PLC_1", name="Result_MW3112", is_active=True)
        self.assertFalse(tag.include_in_failure_analysis)
        measurement = PLCTag.objects.get(plc__plc_id="PLC_1", name="Coil_Short_MW3008", is_active=True)
        self.assertTrue(measurement.include_in_failure_analysis)
        diode = PLCTag.objects.get(plc__plc_id="PLC_1", name="Diode_Test_MW5026", is_active=True)
        self.assertFalse(diode.include_in_failure_analysis)

    def test_import_persists_per_tag_state_mapping(self):
        self._login(self.admin)
        rows = [
            [*self.rows[0], False, "{}"],
            [*self.rows[1], True, '{"0":"NOT_TESTED","1":"PASS","3":"FAIL"}'],
        ]
        response = self.client.post(
            "/api/v1/config/plc-import/confirm/",
            {
                "station_id": self.station.pk,
                "file": make_workbook(rows, include_mapping_column=True),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 200, response.data)
        tag = PLCTag.objects.get(
            plc__plc_id="PLC_1", name="Coil_Short_MW3008", is_active=True
        )
        self.assertEqual(tag.state_mapping, {
            "0": "NOT_TESTED", "1": "PASS", "3": "FAIL",
        })
        tags_response = self.client.get(
            f"/api/v1/config/stations/{self.station.pk}/plcs/"
        )
        self.assertEqual(tags_response.status_code, 200)
        configured = next(
            item for item in tags_response.data[0]["tags"]
            if item["name"] == "Coil_Short_MW3008"
        )
        self.assertEqual(configured["state_mapping"], tag.state_mapping)

    def test_invalid_tag_state_mapping_json_is_rejected(self):
        self._login(self.admin)
        rows = [
            [*self.rows[0], False, "{}"],
            [*self.rows[1], True, "not-json"],
        ]
        response = self.client.post(
            "/api/v1/config/plc-import/preview/",
            {
                "station_id": self.station.pk,
                "file": make_workbook(rows, include_mapping_column=True),
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any(
            error["field"] == "State_Mapping_JSON"
            for error in response.data["errors"]
        ))

    def test_import_persists_per_tag_state_mapping(self):
        self._login(self.admin)
        rows = [
            [*self.rows[0], False, "{}"],
            [*self.rows[1], True, '{"0":"NOT_TESTED","1":"PASS","3":"FAIL"}'],
        ]
        response = self.client.post(
            "/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(rows, include_mapping_column=True)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200, response.data)
        tag = PLCTag.objects.get(plc__plc_id="PLC_1", name="Coil_Short_MW3008", is_active=True)
        self.assertEqual(tag.state_mapping, {
            "0": "NOT_TESTED", "1": "PASS", "3": "FAIL",
        })
        response = self.client.get(f"/api/v1/config/stations/{self.station.pk}/plcs/")
        self.assertEqual(response.status_code, 200)
        configured = next(
            item for item in response.data[0]["tags"]
            if item["name"] == "Coil_Short_MW3008"
        )
        self.assertEqual(configured["state_mapping"], tag.state_mapping)

    def test_invalid_tag_state_mapping_json_is_rejected(self):
        self._login(self.admin)
        rows = [
            [*self.rows[0], False, "{}"],
            [*self.rows[1], True, "not-json"],
        ]
        response = self.client.post(
            "/api/v1/config/plc-import/preview/",
            {"station_id": self.station.pk, "file": make_workbook(rows, include_mapping_column=True)},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any(
            error["field"] == "State_Mapping_JSON"
            for error in response.data["errors"]
        ))

    def test_replace_deactivates_missing_plc_and_preserves_event(self):
        self._login(self.admin)
        old = PLCDevice.objects.create(station=self.station, plc_id="OLD", name="Old PLC", ip_address="192.168.0.2")
        ProductionEvent.objects.create(
            plant=self.station.production_line.plant,
            production_line=self.station.production_line, station=self.station,
            plc=old, result=ProductionEvent.Result.PASS, tag_values={"old": 1},
        )
        response = self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        old.refresh_from_db()
        self.assertFalse(old.is_active)
        self.assertEqual(ProductionEvent.objects.count(), 1)
        self.assertTrue(ProductionEvent.objects.filter(plc=old).exists())

    def test_invalid_workbook_does_not_change_database(self):
        self._login(self.admin)
        bad_rows = [["PLC_1", "PLC One", "not-an-ip", "siemens_s7", 0, 1,
                     "Result_MW3112", "MW3112", "int16", "result"]]
        response = self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(bad_rows)}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PLCDevice.objects.count(), 0)

    def test_inactive_tag_versions_are_preserved_and_active_uniqueness_is_enforced(self):
        self._login(self.admin)
        self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.assertEqual(PLCTag.objects.filter(plc__plc_id="PLC_1", name="Result_MW3112").count(), 2)
        self.assertEqual(PLCTag.objects.filter(plc__plc_id="PLC_1", name="Result_MW3112", is_active=True).count(), 1)

    def test_replacement_extends_station_table_without_dropping_columns(self):
        from django.db import connection
        from core.services.station_tables import clear_schema_cache

        clear_schema_cache()
        self._login(self.admin)
        response = self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(self.rows)}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        table = response.data["station_table"]
        self.assertEqual(response.data["station_table_active_columns"], 2)
        replacement = [
            ["PLC_2", "PLC Two", "192.168.0.9", "siemens_s7", 0, 1, "Result_MW3112", "MW3112", "int16", "result"],
            ["PLC_2", "PLC Two", "192.168.0.9", "siemens_s7", 0, 1, "Pull_In_MW422", "MW422", "int16", "measurement"],
        ]
        response = self.client.post("/api/v1/config/plc-import/confirm/",
            {"station_id": self.station.pk, "file": make_workbook(replacement)}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["station_table"], table)
        self.assertEqual(response.data["station_table_active_columns"], 2)
        with connection.cursor() as cursor:
            columns = {column.name for column in connection.introspection.get_table_description(cursor, table)}
        self.assertTrue({"plc_1__result_mw3112", "plc_1__coil_short_mw3008",
                         "plc_2__result_mw3112", "plc_2__pull_in_mw422"} <= columns)
