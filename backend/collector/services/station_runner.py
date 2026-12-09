import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable

from django.conf import settings
from django.utils import timezone

from collector.adapters.mock_plc import MockPLCAdapter
from collector.services.event_detector import ProductionEventDetector
from core.services.machine_state import UNKNOWN, classify_machine_state, parse_machine_state_config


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


class ConnectionStatus:
    UNKNOWN = "UNKNOWN"
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class MachineStateSample:
    """One machine-state observation of one PLC (RUNNING, IDLE or UNKNOWN)."""

    plc_id: str
    state: str
    observed_at: datetime
    source_tag: str
    raw_value: int | None = None
    connection_status: str = ConnectionStatus.CONNECTED
    detail: str = ""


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
        self.pending_detections: dict[str, tuple[Any, datetime]] = {}
        processing_value = detection.get("processing_value", 3)
        factory = adapter_factory or MockPLCAdapter
        gap_factor = getattr(settings, "CYCLE_TIME_MAX_POLL_GAP_FACTOR", 5)
        max_poll_gap_seconds = gap_factor * self.result_polling_interval_ms / 1000

        self.adapters = {}
        self.detectors = {}
        self.last_errors: dict[str, str] = {}
        self.next_reconnect_at: dict[str, float] = {}
        self.plc_states: dict[str, PLCReadingState] = {}
        # Machine state is read only from PLCs that carry a machine_state tag, and only
        # when the station maps its raw values; nothing is assumed otherwise.
        self.machine_state_config = parse_machine_state_config(station_config.get("machine_state"))
        self.state_tags: dict[str, str] = {}
        self.next_state_read_at: dict[str, float] = {}
        self.state_samples: list[MachineStateSample] = []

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
            state_tag = next((tag["name"] for tag in plc_config["tags"] if tag.get("role") == "machine_state"), None)
            if state_tag and self.machine_state_config:
                self.state_tags[plc_id] = state_tag
                self.next_state_read_at[plc_id] = 0.0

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
                if detection is not None:
                    # Keep the completed result pending until its measurement snapshot
                    # is read successfully. A transient measurement-read failure must
                    # not silently discard an already-detected production event.
                    self.pending_detections[plc_id] = (detection, observed_at)

                pending = self.pending_detections.get(plc_id)
                if pending is not None:
                    pending_result, event_occurred_at = pending
                    if hasattr(adapter, "read_measurements"):
                        measurements = adapter.read_measurements(self.trigger_tag)
                    else:
                        measurements = adapter.read_all()
                        measurements.pop(self.trigger_tag, None)
                    event_values = {**measurements, self.trigger_tag: pending_result.raw_value}
                    current_values.update(event_values)
                    events.append(DetectedProductionEvent(
                        plant_id=self.plant_id, line_id=self.line_id,
                        station_id=self.station_id, plc_id=plc_id,
                        result=pending_result.result, raw_result_value=pending_result.raw_value,
                        tag_values=event_values, occurred_at=event_occurred_at,
                        cycle_start_at=pending_result.cycle_started_at,
                        cycle_time_seconds=pending_result.cycle_time_seconds,
                    ))
                    self.pending_detections.pop(plc_id, None)

                state_tag = self.state_tags.get(plc_id)
                # state_tags is filled only when machine_state_config is set (see __init__).
                if state_tag and self.machine_state_config and self.clock() >= self.next_state_read_at[plc_id]:
                    self.next_state_read_at[plc_id] = self.clock() + self.polling_interval_ms / 1000
                    try:
                        raw_state = adapter.read_tag(state_tag) if hasattr(adapter, "read_tag") else adapter.read_all()[state_tag]
                    except Exception as exc:
                        # The optional state signal must never interrupt production collection; a real
                        # connection loss surfaces on the next result read.
                        state, raw_state, detail = UNKNOWN, None, f"Machine state read failed: {exc}"
                    else:
                        current_values[state_tag] = raw_state
                        state = classify_machine_state(raw_state, self.machine_state_config)
                        detail = "" if state != UNKNOWN else f"Value {raw_state} is not a configured running or stopped value."
                    self.state_samples.append(MachineStateSample(
                        plc_id=plc_id, state=state, observed_at=self.wall_clock(), source_tag=state_tag,
                        raw_value=raw_state, detail=detail,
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
                if plc_id in self.state_tags:
                    # A failed read is never idle time: the machine state is unknown.
                    self.state_samples.append(MachineStateSample(
                        plc_id=plc_id, state=UNKNOWN, observed_at=self.wall_clock(),
                        source_tag=self.state_tags[plc_id], connection_status=ConnectionStatus.ERROR,
                        detail=self.last_errors[plc_id],
                    ))
        return events

    def drain_state_samples(self) -> list[MachineStateSample]:
        samples, self.state_samples = self.state_samples, []
        return samples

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
