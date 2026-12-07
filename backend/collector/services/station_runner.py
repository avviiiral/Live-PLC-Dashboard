import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable

from django.conf import settings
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
    cycle_start_at: datetime | None = None
    cycle_time_seconds: float | None = None
    inter_cycle_interval_seconds: float | None = None
    idle_time_seconds: float = 0.0


class ConnectionStatus:
    UNKNOWN = "UNKNOWN"
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class PLCReadingState:
    """Latest observed state of one PLC, as persisted to the live snapshot."""

    plc_id: str
    status: str = ConnectionStatus.UNKNOWN
    tag_values: dict[str, int] = field(default_factory=dict)
    last_success_at: datetime | None = None
    last_attempt_at: datetime | None = None
    last_error: str = ""


class StationRunner:
    """Coordinate independent PLC adapters and event detectors for one station."""

    def __init__(
        self,
        plant_config: dict[str, Any],
        line_config: dict[str, Any],
        station_config: dict[str, Any],
        adapter_factory: Callable[[dict[str, Any]], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = timezone.now,
    ):
        self.plant_id = plant_config["plant_id"]
        self.line_id = line_config["line_id"]
        self.station_id = station_config["station_id"]
        self.polling_interval_ms = station_config["polling_interval_ms"]
        self.reconnect_interval_ms = station_config["reconnect_interval_ms"]
        self.reconnect_interval_seconds = self.reconnect_interval_ms / 1000
        self.clock = clock
        self.wall_clock = wall_clock

        detection = station_config["event_detection"]
        result_mapping = {int(key): value for key, value in detection["result_mapping"].items()}
        self.trigger_tag = detection["trigger_tag"]
        self.result_polling_interval_ms = int(detection.get("result_polling_interval_ms", 200))
        if self.result_polling_interval_ms < 50:
            raise ValueError("result_polling_interval_ms must be at least 50 ms.")
        self.idle_threshold_seconds = float(detection.get("idle_threshold_seconds", 60))
        if self.idle_threshold_seconds < 0:
            raise ValueError("idle_threshold_seconds cannot be negative.")
        self.previous_completed_at: dict[str, datetime] = {}
        processing_value = detection.get("processing_value", 3)
        factory = adapter_factory or MockPLCAdapter
        gap_factor = getattr(settings, "CYCLE_TIME_MAX_POLL_GAP_FACTOR", 5)
        max_poll_gap_seconds = gap_factor * self.result_polling_interval_ms / 1000

        self.adapters = {}
        self.detectors = {}
        self.last_errors: dict[str, str] = {}
        self.next_reconnect_at: dict[str, float] = {}
        self.plc_states: dict[str, PLCReadingState] = {}

        for plc_config in station_config["plcs"]:
            plc_id = plc_config["plc_id"]
            self.adapters[plc_id] = factory(plc_config)
            self.detectors[plc_id] = ProductionEventDetector(
                active_values=detection["active_values"],
                rearm_value=detection["rearm_value"],
                processing_value=processing_value,
                result_mapping=result_mapping,
                max_poll_gap_seconds=max_poll_gap_seconds,
            )
            self.next_reconnect_at[plc_id] = 0.0
            self.plc_states[plc_id] = PLCReadingState(plc_id=plc_id)
            configured_tags = {tag["name"] for tag in plc_config["tags"]}
            if self.trigger_tag not in configured_tags:
                raise ValueError(
                    f"Trigger tag '{self.trigger_tag}' is missing from PLC '{plc_id}'."
                )

    def _disconnect_after_error(self, plc_id: str, adapter: Any, error: Exception):
        self.last_errors[plc_id] = str(error)
        try:
            adapter.disconnect()
        except Exception as disconnect_error:
            self.last_errors[plc_id] += f"; disconnect error: {disconnect_error}"
        self.next_reconnect_at[plc_id] = self.clock() + self.reconnect_interval_seconds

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
                        raise ConnectionError(f"PLC '{plc_id}' did not establish a connection.")
                if hasattr(adapter, "read_tag"):
                    result_value = adapter.read_tag(self.trigger_tag)
                else:
                    # Compatibility for custom adapters that still expose read_all only.
                    result_value = adapter.read_all()[self.trigger_tag]
                observed_monotonic = self.clock()
                observed_at = self.wall_clock()
                detection = self.detectors[plc_id].observe(
                    result_value, observed_monotonic, observed_at,
                )
                self.last_errors.pop(plc_id, None)
                self.next_reconnect_at[plc_id] = 0.0

                current_values = dict(self.plc_states[plc_id].tag_values)
                current_values[self.trigger_tag] = result_value
                event_values = None
                if detection is not None:
                    if hasattr(adapter, "read_measurements"):
                        measurements = adapter.read_measurements(self.trigger_tag)
                    else:
                        measurements = adapter.read_all()
                        measurements.pop(self.trigger_tag, None)
                    event_values = {**measurements, self.trigger_tag: result_value}
                    current_values.update(event_values)
                    previous_at = self.previous_completed_at.get(plc_id)
                    if previous_at is not None:
                        interval = max(0.0, (observed_at - previous_at).total_seconds())
                        idle_seconds = max(0.0, interval - self.idle_threshold_seconds)
                    else:
                        interval = None
                        idle_seconds = 0.0
                    self.previous_completed_at[plc_id] = observed_at
                    events.append(DetectedProductionEvent(
                        plant_id=self.plant_id, line_id=self.line_id,
                        station_id=self.station_id, plc_id=plc_id,
                        result=detection.result, raw_result_value=detection.raw_value,
                        tag_values=event_values, occurred_at=observed_at,
                        cycle_start_at=detection.cycle_started_at,
                        cycle_time_seconds=detection.cycle_time_seconds,
                        inter_cycle_interval_seconds=interval,
                        idle_time_seconds=idle_seconds,
                    ))

                self.plc_states[plc_id] = PLCReadingState(
                    plc_id=plc_id, status=ConnectionStatus.CONNECTED, tag_values=current_values,
                    last_success_at=observed_at, last_attempt_at=observed_at, last_error="",
                )
            except Exception as exc:
                self._disconnect_after_error(plc_id, adapter, exc)
                # A missed or failed read means the cycle was not continuously
                # observed; keep PASS/FAIL detection but discard its timing.
                self.detectors[plc_id].invalidate_cycle_timing()
                self.plc_states[plc_id] = replace(
                    self.plc_states[plc_id], status=ConnectionStatus.ERROR,
                    last_attempt_at=self.wall_clock(), last_error=self.last_errors[plc_id],
                )
        return events

    def snapshot_states(self) -> list[PLCReadingState]:
        return list(self.plc_states.values())

    def mark_all_disconnected(self, reason: str) -> list[PLCReadingState]:
        for plc_id, state in self.plc_states.items():
            self.plc_states[plc_id] = replace(
                state, status=ConnectionStatus.DISCONNECTED, last_error=reason,
            )
        return self.snapshot_states()

    def disconnect_all(self) -> None:
        for plc_id, adapter in self.adapters.items():
            try:
                adapter.disconnect()
            except Exception as exc:
                self.last_errors[plc_id] = str(exc)
