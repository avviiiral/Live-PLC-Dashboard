import uuid
from typing import cast
from unittest.mock import Mock

from django.test import SimpleTestCase

from collector.services.collector_service import (
    StationCollector,
    build_station_collectors,
)
from collector.services.station_runner import DetectedProductionEvent, StationRunner


class FakeRunner:
    # Same contract as StationRunner: results are polled fast, snapshots at the station interval.
    station_id = "MIDDLE-TESTING"
    polling_interval_ms = 1000
    result_polling_interval_ms = 200

    def __init__(self):
        self.events = []
        self.disconnected = False

    def poll_once(self):
        events = self.events
        self.events = []
        return events

    def disconnect_all(self):
        self.disconnected = True


def make_event():
    return DetectedProductionEvent(
        plant_id="BGLIIN",
        line_id="20-AMP-MANUAL",
        station_id="MIDDLE-TESTING",
        plc_id="PLC-1",
        result="PASS",
        raw_result_value=1,
        tag_values={"Result_MW3112": 1},
    )


class StationCollectorTests(SimpleTestCase):

    def setUp(self):
        self.runner = FakeRunner()
        self.save_event = Mock()
        self.collector = StationCollector(
            cast(StationRunner, self.runner),  # duck-typed double: only what StationCollector uses
            save_event=self.save_event,
        )

    def test_loop_follows_result_polling_and_snapshots_follow_station_polling(self):
        self.assertEqual(self.collector.polling_interval_seconds, 0.2)
        self.assertEqual(self.collector.snapshot_interval_seconds, 1.0)

    def test_detected_event_is_delivered(self):
        event = make_event()
        self.runner.events = [event]

        result = self.collector.poll_once()

        self.save_event.assert_called_once_with(event)
        self.assertEqual(result["detected"], 1)
        self.assertEqual(result["pending"], 0)
        self.assertEqual(result["delivered"], 1)

    def test_failed_delivery_remains_pending(self):
        event = make_event()
        self.runner.events = [event]
        self.save_event.side_effect = RuntimeError("Database unavailable")

        result = self.collector.poll_once()

        self.assertEqual(result["pending"], 1)
        self.assertIn(event.event_uuid, self.collector.pending_events)

    def test_pending_event_is_retried_with_same_uuid(self):
        event = make_event()
        self.runner.events = [event]
        self.save_event.side_effect = [
            RuntimeError("Temporary failure"),
            None,
        ]

        first = self.collector.poll_once()
        second = self.collector.poll_once()

        self.assertEqual(first["pending"], 1)
        self.assertEqual(second["pending"], 0)
        self.assertEqual(second["delivered"], 1)

        first_attempt = self.save_event.call_args_list[0].args[0]
        second_attempt = self.save_event.call_args_list[1].args[0]

        self.assertEqual(first_attempt.event_uuid, event.event_uuid)
        self.assertEqual(second_attempt.event_uuid, event.event_uuid)

    def test_duplicate_event_uuid_is_not_queued_twice(self):
        event = make_event()
        self.runner.events = [event, event]

        result = self.collector.poll_once()

        self.assertEqual(result["detected"], 2)
        self.assertEqual(result["pending"], 0)
        self.save_event.assert_called_once_with(event)

    def test_build_mock_collectors_from_configuration(self):
        config = {
            "plants": [
                {
                    "plant_id": "TEST",
                    "lines": [
                        {
                            "line_id": "LINE-1",
                            "stations": [
                                {
                                    "station_id": "STATION-1",
                                    "polling_interval_ms": 1000,
                                    "reconnect_interval_ms": 3000,
                                    "event_detection": {
                                        "trigger_tag": "Result_MW3112",
                                        "active_values": [1, 2],
                                        "rearm_value": 0,
                                        "result_mapping": {
                                            "1": "PASS",
                                            "2": "FAIL",
                                        },
                                    },
                                    "plcs": [
                                        {
                                            "plc_id": "PLC-1",
                                            "name": "Mock PLC",
                                            "tags": [
                                                {
                                                    "name": "Result_MW3112",
                                                    "address": "MW3112",
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ]
        }

        collectors = build_station_collectors(
            config=config,
            plc_mode="mock",
        )

        self.assertEqual(len(collectors), 1)
        self.assertIn("PLC-1", collectors[0].runner.adapters)

    def test_invalid_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            build_station_collectors(
                config={"plants": []},
                plc_mode="invalid",
            )


class ConnectionCleanupTests(SimpleTestCase):
    def test_failing_connection_cleanup_never_raises(self):
        from unittest.mock import patch
        from collector.services import collector_service

        broken = Mock(in_atomic_block=False, alias="default")
        broken.close_if_unusable_or_obsolete.side_effect = RuntimeError("socket closed")
        broken.close.side_effect = RuntimeError("socket closed")
        with patch.object(collector_service.connections, "all", return_value=[broken]):
            collector_service._discard_broken_connections()
            collector_service._close_thread_connections()
        broken.close_if_unusable_or_obsolete.assert_called_once()
        broken.close.assert_called_once()

    def test_failed_delivery_with_broken_cleanup_keeps_event_pending(self):
        from unittest.mock import patch
        from collector.services import collector_service

        runner = FakeRunner()
        runner.events = [make_event()]
        collector = StationCollector(cast(StationRunner, runner), save_event=Mock(side_effect=RuntimeError("db down")))
        broken = Mock(in_atomic_block=False, alias="default")
        broken.close_if_unusable_or_obsolete.side_effect = RuntimeError("socket closed")
        with patch.object(collector_service.connections, "all", return_value=[broken]):
            result = collector.poll_once()
        self.assertEqual(result["pending"], 1)
