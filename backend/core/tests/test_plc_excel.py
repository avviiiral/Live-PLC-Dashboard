from io import BytesIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from openpyxl import Workbook
from rest_framework.test import APIClient

from core.models import Plant, ProductionLine, Station, PLCDevice, PLCTag, ProductionEvent


def make_workbook(plc_rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "PLC_Tags"
    sheet.append(["PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
                  "Tag_Name", "Address", "Data_Type", "Role"])
    for row in plc_rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    output.name = "plc_configuration.xlsx"
    output.size = len(output.getvalue())
    return output


class PLCImportAPITests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_superuser("root", "root@example.com", "test-password")
        self.user = user_model.objects.create_user("operator", password="test-password")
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
