from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import PLCTag, Role, UserProfile
from core.tests.factories import ist, make_event, make_station


class FailureReasonAnalysisTests(TestCase):
    def setUp(self):
        self.station = make_station(tags=(
            ("Result_MW3112", "MW3112", "result"),
            ("Coil_Short_MW3008", "MW3008", "measurement"),
            ("Continuity_ON_MW412", "MW412", "measurement"),
            ("Diode_Test_MW5026", "MW5026", "measurement"),
            ("Pull_In", "MW422", "measurement"),
            ("Coil_Resistance_MW426", "MW426", "measurement"),
        ))
        self.station.tag_state_mapping = {"0": "NOT_TESTED", "1": "PASS", "2": "FAIL"}
        self.station.save(update_fields=["tag_state_mapping"])
        # Diode Test is a diagnostic measurement, not a production failure reason.
        PLCTag.objects.filter(
            plc__station=self.station, name="Diode_Test_MW5026"
        ).update(include_in_failure_analysis=False)
        user = get_user_model().objects.create_user("failure-reader", password="pw")
        role, _ = Role.objects.get_or_create(
            code="LINE_HEAD", defaults={"name": "Line Head"},
        )
        profile = UserProfile.objects.create(user=user, role=role)
        profile.assigned_lines.set([self.station.production_line])
        self.client = APIClient()
        self.client.force_authenticate(user)

    def test_summary_counts_all_ng_reasons_and_excludes_diode_test(self):
        make_event(self.station, ist(2026, 12, 2, 9, 10), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2, "Continuity_ON_MW412": 1,
            "Diode_Test_MW5026": 2, "Pull_In": 2, "Coil_Resistance_MW426": 0,
        })
        make_event(self.station, ist(2026, 12, 2, 9, 20), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2, "Continuity_ON_MW412": 2,
            "Diode_Test_MW5026": 2, "Pull_In": 1,
        })
        make_event(self.station, ist(2026, 12, 2, 9, 30), result="PASS", tag_values={
            "Result_MW3112": 1, "Coil_Resistance_MW426": 2,
        })
        response = self.client.get("/api/v1/dashboard/summary/", {
            "station_id": self.station.pk, "date_from": "2026-12-02", "date_to": "2026-12-02",
        })
        self.assertEqual(response.status_code, 200, response.data)
        analysis = response.data["failure_analysis"]
        self.assertEqual(analysis["failed_events"], 2)
        self.assertEqual(analysis["failed_test_occurrences"], 4)
        self.assertEqual(analysis["percentage_basis"], "failed_test_occurrences")
        self.assertEqual(analysis["classified_failed_events"], 2)
        self.assertEqual(analysis["unclassified_failed_events"], 0)
        self.assertEqual(analysis["multiple_reason_events"], 2)
        reasons = {item["code"]: item for item in analysis["reasons"]}
        self.assertEqual(reasons["Coil_Short_MW3008"]["count"], 2)
        self.assertEqual(reasons["Continuity_ON_MW412"]["count"], 1)
        self.assertEqual(reasons["Pull_In"]["count"], 1)
        self.assertEqual(reasons["Coil_Resistance_MW426"]["count"], 0)
        self.assertNotIn("Diode_Test_MW5026", reasons)
        self.assertEqual(reasons["Coil_Short_MW3008"]["percentage"], 50.0)
        self.assertEqual(reasons["Continuity_ON_MW412"]["percentage"], 25.0)
        self.assertEqual(reasons["Pull_In"]["percentage"], 25.0)

    def test_hourly_endpoint_groups_failure_reasons_by_reporting_hour(self):
        make_event(self.station, ist(2026, 12, 2, 9, 10), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2,
        })
        make_event(self.station, ist(2026, 12, 2, 9, 20), result="FAIL", tag_values={
            "Result_MW3112": 2, "Continuity_ON_MW412": 2,
        })
        make_event(self.station, ist(2026, 12, 2, 10, 10), result="FAIL", tag_values={
            "Result_MW3112": 2,
        })
        response = self.client.get("/api/v1/dashboard/hourly/", {
            "station_id": self.station.pk, "date_from": "2026-12-02", "date_to": "2026-12-02",
        })
        self.assertEqual(response.status_code, 200, response.data)
        buckets = {item["label"][:5]: item for item in response.data["buckets"]}
        self.assertEqual(buckets["09:00"]["fail"], 2)
        self.assertEqual(buckets["09:00"]["failure_reasons"], [
            {"code": "Coil_Short_MW3008", "name": "Coil_Short_MW3008", "count": 1},
            {"code": "Continuity_ON_MW412", "name": "Continuity_ON_MW412", "count": 1},
        ])
        self.assertEqual(buckets["10:00"]["fail"], 1)
        self.assertEqual(buckets["10:00"]["failure_reasons"], [])
        self.assertEqual(buckets["10:00"]["unclassified_failures"], 1)

    def test_recent_failed_event_includes_all_reasons(self):
        make_event(self.station, ist(2026, 12, 2, 9, 10), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2, "Pull_In": 2, "Diode_Test": 2,
        })
        response = self.client.get("/api/v1/dashboard/recent-events/", {
            "station_id": self.station.pk, "date_from": "2026-12-02", "date_to": "2026-12-02",
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["events"][0]["failure_reasons"], [
            {"code": "Coil_Short_MW3008", "name": "Coil_Short_MW3008"},
            {"code": "Pull_In", "name": "Pull_In"},
        ])
