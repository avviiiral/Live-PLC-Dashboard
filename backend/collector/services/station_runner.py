import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from django.utils import timezone

from collector.adapters.mock_plc import MockPLCAdapter
from collector.services.event_detector import ProductionEventDetector


@dataclass(frozen=True)
class DetectedProductionEvent:
    plant_id: str
    line_id: str
    station_id: str
    plc_id: str
    result: str
    raw_result_value: int
    tag_values: dict[str, int]
    event_uuid: uuid.UUID = field(default_factory=uuid.uuid4)
    occurred_at: datetime = field(default_factory=timezone.now)


class StationRunner:
    """
    Coordinates independent PLC adapters and event detectors for one station.

    Each PLC has its own reconnect schedule and detector state.
    """

    def __init__(
        self,
        plant_config: dict[str, Any],
        line_config: dict[str, Any],
        station_config: dict[str, Any],
        adapter_factory: Callable[[dict[str, Any]], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.plant_id = plant_config["plant_id"]
        self.line_id = line_config["line_id"]
        self.station_id = station_config["station_id"]

        self.polling_interval_ms = station_config["polling_interval_ms"]
        self.reconnect_interval_ms = station_config["reconnect_interval_ms"]

        self.reconnect_interval_seconds = self.reconnect_interval_ms / 1000
        self.clock = clock

        detection = station_config["event_detection"]
        result_mapping = {
            int(key): value
            for key, value in detection["result_mapping"].items()
        }

        self.trigger_tag = detection["trigger_tag"]
        factory = adapter_factory or MockPLCAdapter

        self.adapters = {}
        self.detectors = {}
        self.last_errors: dict[str, str] = {}
        self.next_reconnect_at: dict[str, float] = {}

        for plc_config in station_config["plcs"]:
            plc_id = plc_config["plc_id"]

            self.adapters[plc_id] = factory(plc_config)
            self.detectors[plc_id] = ProductionEventDetector(
                active_values=detection["active_values"],
                rearm_value=detection["rearm_value"],
                result_mapping=result_mapping,
            )

            self.next_reconnect_at[plc_id] = 0.0

            configured_tags = {tag["name"] for tag in plc_config["tags"]}
            if self.trigger_tag not in configured_tags:
                raise ValueError(
                    f"Trigger tag '{self.trigger_tag}' is missing "
                    f"from PLC '{plc_id}'."
                )

    def _disconnect_after_error(self, plc_id: str, adapter: Any, error: Exception):
        self.last_errors[plc_id] = str(error)

        try:
            adapter.disconnect()
        except Exception as disconnect_error:
            self.last_errors[plc_id] += (
                f"; disconnect error: {disconnect_error}"
            )

        self.next_reconnect_at[plc_id] = (
            self.clock() + self.reconnect_interval_seconds
        )

    def poll_once(self) -> list[DetectedProductionEvent]:
        events = []
        now = self.clock()

        for plc_id, adapter in self.adapters.items():
            try:
                if not adapter.is_connected:
                    if now < self.next_reconnect_at[plc_id]:
                        continue

                    adapter.connect()

                    if not adapter.is_connected:
                        raise ConnectionError(
                            f"PLC '{plc_id}' did not establish a connection."
                        )

                values = adapter.read_all()

                if self.trigger_tag not in values:
                    raise KeyError(
                        f"Trigger tag '{self.trigger_tag}' missing "
                        f"from PLC '{plc_id}' reading."
                    )

                detection = self.detectors[plc_id].observe(
                    values[self.trigger_tag]
                )

                self.last_errors.pop(plc_id, None)
                self.next_reconnect_at[plc_id] = 0.0

                if detection is not None:
                    events.append(
                        DetectedProductionEvent(
                            plant_id=self.plant_id,
                            line_id=self.line_id,
                            station_id=self.station_id,
                            plc_id=plc_id,
                            result=detection.result,
                            raw_result_value=detection.raw_value,
                            tag_values=values.copy(),
                        )
                    )

            except Exception as exc:
                self._disconnect_after_error(plc_id, adapter, exc)

        return events

    def disconnect_all(self) -> None:
        for plc_id, adapter in self.adapters.items():
            try:
                adapter.disconnect()
            except Exception as exc:
                self.last_errors[plc_id] = str(exc)
