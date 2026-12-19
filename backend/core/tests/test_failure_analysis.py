from django.contrib.auth.models import User
from rest_framework.test import APIClient, APITestCase

from core.models import PLCTag, ProductionEvent, Role, UserProfile
from core.services.analytics import _failure_reasons
from core.tests.factories import ist, make_event, make_station


class FailureReasonAnalysisTests(APITestCase):
    def setUp(self):
        self.station = make_station(tags=(
            ("Result_MW3112", "MW3112", "result"),
            ("Coil_Short_MW3008", "MW3008", "measurement"),
            ("Continuity_ON_MW412", "MW412", "measurement"),
            ("Diode_Test_MW5026", "MW5026", "measurement"),
            ("Pull_In", "MW422", "measurement"),
            ("Coil_Resistance_MW426", "MW426", "measurement"),
        ))
        self.station.event_detection_config = {
            **self.station.event_detection_config,
            "measurement_result_mapping": {
                "0": "NOT_TESTED", "1": "PASS", "2": "FAIL",
            },
        }
        self.station.save(update_fields=["event_detection_config"])
        # Diode Test is a diagnostic measurement, not a production failure reason.
        PLCTag.objects.filter(
            plc__station=self.station, name="Diode_Test_MW5026"
        ).update(include_in_failure_analysis=False)
        user = User.objects.create_user("failure-reader", password="pw")
        role, _ = Role.objects.get_or_create(
            code="LINE_HEAD", defaults={"name": "Line Head"},
        )
        profile = UserProfile.objects.create(user=user, role=role)
        profile.assigned_lines.set([self.station.production_line])
        self.client = APIClient()
        self.client.force_authenticate(user)

    def _make_event_with_snapshot(self, occurred_at, result, tag_values):
        event = make_event(
            self.station, occurred_at, result=result, tag_values=tag_values
        )
        event.failure_tag_config_snapshot = {}
        station_config = event.station.event_detection_config
        configured_result_mapping = (
            station_config.get("result_mapping", {})
            if isinstance(station_config, dict)
            else {}
        )
        event.failure_tag_config_snapshot["_meta"] = {
            "measurement_result_mapping": station_config.get(
                "measurement_result_mapping", {}
            )
        }
        for tag in PLCTag.objects.filter(
            plc=event.plc,
            role__in=(PLCTag.TagRole.RESULT, PLCTag.TagRole.MEASUREMENT),
        ):
            mapping = tag.state_mapping
            # Match collector persistence: the station-level result mapping is
            # the fallback when the dynamically identified result tag has no
            # tag-specific mapping.
            if tag.role == PLCTag.TagRole.RESULT and not mapping:
                mapping = (
                    configured_result_mapping
                    if isinstance(configured_result_mapping, dict)
                    else {}
                )
            event.failure_tag_config_snapshot[tag.name] = {
                "role": tag.role,
                "include": tag.include_in_failure_analysis,
                "state_mapping": mapping if tag.role == PLCTag.TagRole.RESULT else {},
            }
        event.save(update_fields=["failure_tag_config_snapshot"])
        return event

    def test_summary_counts_all_ng_reasons_and_excludes_diode_test(self):
        self._make_event_with_snapshot(ist(2026, 12, 2, 9, 10), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2, "Continuity_ON_MW412": 1,
            "Diode_Test_MW5026": 2, "Pull_In": 2, "Coil_Resistance_MW426": 0,
        })
        self._make_event_with_snapshot(ist(2026, 12, 2, 9, 20), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2, "Continuity_ON_MW412": 2,
            "Diode_Test_MW5026": 2, "Pull_In": 1,
        })
        self._make_event_with_snapshot(ist(2026, 12, 2, 9, 30), result="PASS", tag_values={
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
        self._make_event_with_snapshot(ist(2026, 12, 2, 9, 10), result="FAIL", tag_values={
            "Result_MW3112": 2, "Coil_Short_MW3008": 2,
        })
        self._make_event_with_snapshot(ist(2026, 12, 2, 9, 20), result="FAIL", tag_values={
            "Result_MW3112": 2, "Continuity_ON_MW412": 2,
        })
        self._make_event_with_snapshot(ist(2026, 12, 2, 10, 10), result="FAIL", tag_values={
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
        self._make_event_with_snapshot(ist(2026, 12, 2, 9, 10), result="FAIL", tag_values={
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
 
    def test_master_result_gates_configured_measurement_failure_reasons(self):
        config = {
            "dynamic-result-name": {
                "role": PLCTag.TagRole.RESULT, "include": False,
                "state_mapping": {"1": "PASS", "2": "FAIL"},
            },
            "dynamic-measurement-name": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {"1": "PASS", "2": "FAIL"},
            },
            "excluded-measurement": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": False,
                "state_mapping": {"2": "FAIL"},
            },
        }
        self.assertEqual(
            _failure_reasons(
                {"dynamic-result-name": 1, "dynamic-measurement-name": 2}, config
            ),
            [],
        )
        self.assertEqual(
            _failure_reasons(
                {"dynamic-result-name": 2, "dynamic-measurement-name": 2,
                 "excluded-measurement": 2}, config
            ),
            [{"code": "dynamic-measurement-name", "name": "dynamic-measurement-name"}],
        )
        self.assertEqual(
            _failure_reasons(
                {"dynamic-result-name": 2, "dynamic-measurement-name": 1}, config
            ),
            [],
        )

    def test_station_level_mapping_is_shared_by_all_measurement_tags(self):
        config = {
            "_meta": {"measurement_result_mapping": {
                "0": "NOT_TESTED", "1": "PASS", "2": "FAIL"
            }},
            "dynamic-result": {
                "role": PLCTag.TagRole.RESULT, "include": False,
                "state_mapping": {"1": "PASS", "2": "FAIL"},
            },
            "measurement-one": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {},
            },
            "measurement-two": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {},
            },
            "excluded-measurement": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": False,
                "state_mapping": {},
            },
        }
        self.assertEqual(
            _failure_reasons({
                "dynamic-result": 2, "measurement-one": 2,
                "measurement-two": 1, "excluded-measurement": 2,
            }, config),
            [{"code": "measurement-one", "name": "measurement-one"}],
        )

    def test_legacy_per_tag_snapshots_remain_supported(self):
        legacy = {
            "dynamic-result": {
                "role": PLCTag.TagRole.RESULT, "include": False,
                "state_mapping": {"2": "FAIL"},
            },
            "legacy-measurement": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {"8": "FAIL"},
            },
        }
        self.assertEqual(
            _failure_reasons(
                {"dynamic-result": 2, "legacy-measurement": 8}, legacy
            ),
            [{"code": "legacy-measurement", "name": "legacy-measurement"}],
        )

    def test_value_mappings_are_independent_per_plc_tag(self):
        config = {
            "configured-result": {
                "role": PLCTag.TagRole.RESULT, "include": False,
                "state_mapping": {"2": "FAIL"},
            },
            "measurement-x": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {"8": "FAIL"},
            },
            "measurement-y": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {"3": "FAIL"},
            },
        }
        self.assertEqual(
            _failure_reasons(
                {"configured-result": 2, "measurement-x": 8, "measurement-y": 1},
                config,
            ),
            [{"code": "measurement-x", "name": "measurement-x"}],
        )
        self.assertEqual(
            _failure_reasons(
                {"configured-result": 2, "measurement-x": 1, "measurement-y": 3},
                config,
            ),
            [{"code": "measurement-y", "name": "measurement-y"}],
        )

    def test_unmapped_or_non_fail_values_remain_unclassified(self):
        config = {
            "configured-result": {
                "role": PLCTag.TagRole.RESULT, "include": False,
                "state_mapping": {"2": "FAIL"},
            },
            "measurement-a": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {"1": "PASS"},
            },
            "measurement-b": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": False,
                "state_mapping": {"2": "FAIL"},
            },
            "measurement-c": {
                "role": PLCTag.TagRole.MEASUREMENT, "include": True,
                "state_mapping": {},
            },
        }
        self.assertEqual(
            _failure_reasons(
                {"configured-result": 2, "measurement-a": 1,
                 "measurement-b": 2, "measurement-c": 2},
                config,
            ),
            [],
        )

    def test_event_snapshot_is_not_reinterpreted_after_mapping_change(self):
        event = self._make_event_with_snapshot(
            ist(2026, 12, 2, 9, 40),
            "FAIL",
            {"Result_MW3112": 2, "Coil_Short_MW3008": 2},
        )
        tag = PLCTag.objects.get(plc=event.plc, name="Coil_Short_MW3008")
        self.assertEqual(
            _failure_reasons(event.tag_values, event.failure_tag_config_snapshot),
            [{"code": "Coil_Short_MW3008", "name": "Coil_Short_MW3008"}],
        )
        tag.state_mapping = {"2": "PASS"}
        tag.save(update_fields=["state_mapping"])
        event.refresh_from_db()
        self.assertEqual(
            _failure_reasons(event.tag_values, event.failure_tag_config_snapshot),
            [{"code": "Coil_Short_MW3008", "name": "Coil_Short_MW3008"}],
        )
