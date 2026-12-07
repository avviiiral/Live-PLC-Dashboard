import logging
import threading
import time
from typing import Any, Callable

from django.conf import settings
from django.db import connections

from collector.adapters.mock_plc import MockPLCAdapter
from collector.adapters.siemens_s7 import SiemensS7Adapter
from collector.services.event_persistence import save_production_event
from collector.services.live_snapshots import LiveSnapshotWriter
from collector.services.machine_state import MachineStateRecorder
from collector.services.station_runner import StationRunner
from core.models import Station
from core.services.database_plc_config import load_database_plc_config
from core.services.machine_state import max_observation_gap_seconds
from core.services.station_tables import ensure_station_table

logger = logging.getLogger(__name__)

ERROR_LOG_INTERVAL_SECONDS = 60


def _close_thread_connections() -> None:
    """Release this thread's DB connections when the collector thread ends."""
    for connection in connections.all(initialized_only=True):
        if connection.in_atomic_block:
            continue
        try:
            connection.close()
        except Exception:
            logger.warning("Could not close database connection %s at collector shutdown.",
                           connection.alias, exc_info=True)


def _discard_broken_connections() -> None:
    """Drop this thread's unusable DB connections so the next query reconnects.

    Collector threads live for the whole process, so Django's per-request
    connection housekeeping never runs for them.
    """
    for connection in connections.all(initialized_only=True):
        if connection.in_atomic_block:
            continue
        try:
            connection.close_if_unusable_or_obsolete()
        except Exception:
            # Called from error handlers: never let cleanup mask the original failure.
            logger.warning("Could not reset database connection %s.", connection.alias, exc_info=True)


class StationCollector:
    """Continuous polling, live snapshots and event delivery for one configured station."""

    def __init__(
        self,
        runner: StationRunner,
        save_event: Callable = save_production_event,
        save_snapshots: Callable | None = None,
        record_states: Callable | None = None,
    ):
        self.runner = runner
        self.save_event = save_event
        self.pending_events = {}
        self.polling_interval_seconds = runner.result_polling_interval_ms / 1000
        self.snapshot_interval_seconds = runner.polling_interval_ms / 1000
        self._last_snapshot_at: float | None = None
        if save_snapshots is None and hasattr(runner, "snapshot_states"):
            save_snapshots = LiveSnapshotWriter(runner.plant_id, runner.line_id, runner.station_id)
        self.save_snapshots = save_snapshots
        self._last_snapshot_error_logged_at: float | None = None
        if record_states is None and getattr(runner, "state_tags", None):
            record_states = MachineStateRecorder(
                runner.plant_id, runner.line_id, runner.station_id,
                max_gap_seconds=max_observation_gap_seconds(runner.polling_interval_ms),
            )
        self.record_states = record_states
        self._last_state_error_logged_at: float | None = None

    def _deliver_pending(self) -> int:
        delivered = 0
        for event_uuid, event in list(self.pending_events.items()):
            try:
                self.save_event(event)
                self.pending_events.pop(event_uuid, None)
                delivered += 1
                logger.info(
                    "Production event delivered: station=%s plc=%s result=%s cycle_time=%s event_uuid=%s",
                    event.station_id, event.plc_id, event.result,
                    getattr(event, "cycle_time_seconds", None), event.event_uuid,
                )
            except Exception:
                logger.exception(
                    "Production event delivery failed; retaining for retry: event_uuid=%s",
                    event_uuid,
                )
                _discard_broken_connections()
        return delivered

    def _persist_snapshots(self, states=None) -> int:
        if self.save_snapshots is None:
            return 0
        try:
            return self.save_snapshots(states if states is not None else self.runner.snapshot_states())
        except Exception:
            now = time.monotonic()
            last = self._last_snapshot_error_logged_at
            if last is None or now - last >= ERROR_LOG_INTERVAL_SECONDS:
                logger.exception("Live PLC snapshot update failed: station=%s", self.runner.station_id)
                self._last_snapshot_error_logged_at = now
            _discard_broken_connections()
            return 0

    def _record_states(self) -> int:
        """Persist machine-state samples; the recorder keeps unwritten ones for the next poll."""
        if self.record_states is None:
            return 0
        try:
            return self.record_states(self.runner.drain_state_samples())
        except Exception:
            now = time.monotonic()
            last = self._last_state_error_logged_at
            if last is None or now - last >= ERROR_LOG_INTERVAL_SECONDS:
                logger.exception("Machine state update failed: station=%s", self.runner.station_id)
                self._last_state_error_logged_at = now
            _discard_broken_connections()
            return 0

    def poll_once(self) -> dict[str, int]:
        events = self.runner.poll_once()
        for event in events:
            self.pending_events.setdefault(event.event_uuid, event)
        delivered = self._deliver_pending()
        machine_states = self._record_states()
        now = time.monotonic()
        snapshots = 0
        if self._last_snapshot_at is None or now - self._last_snapshot_at >= self.snapshot_interval_seconds:
            snapshots = self._persist_snapshots()
            self._last_snapshot_at = now
        return {
            "detected": len(events), "pending": len(self.pending_events),
            "delivered": delivered, "snapshots": snapshots, "machine_states": machine_states,
        }

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop_event = stop_event or threading.Event()
        logger.info("Starting collector for station %s", self.runner.station_id)
        try:
            while not stop_event.is_set():
                started_at = time.monotonic()
                try:
                    self.poll_once()
                except Exception:
                    logger.exception("Unexpected collector cycle error: station=%s", self.runner.station_id)
                elapsed = time.monotonic() - started_at
                stop_event.wait(max(0, self.polling_interval_seconds - elapsed))
        finally:
            self._deliver_pending()
            self._record_states()
            if self.pending_events:
                logger.error(
                    "Collector stopped with %s undelivered event(s) in memory for station %s.",
                    len(self.pending_events), self.runner.station_id,
                )
            self.runner.disconnect_all()
            if self.save_snapshots is not None:
                self._persist_snapshots(self.runner.mark_all_disconnected("Collector stopped."))
            _close_thread_connections()
            logger.info("Collector stopped for station %s", self.runner.station_id)


def prepare_station_tables(config: dict[str, Any]) -> None:
    """Best-effort creation/extension of each configured station's physical table.

    Failures are logged; persistence retries the synchronization per event.
    """
    for plant in config["plants"]:
        for line in plant["lines"]:
            for station_config in line["stations"]:
                try:
                    station = Station.objects.get(
                        station_id=station_config["station_id"],
                        production_line__line_id=line["line_id"],
                        production_line__plant__plant_id=plant["plant_id"],
                    )
                    ensure_station_table(station)
                except Exception:
                    logger.exception(
                        "Could not synchronize the production table for station %s.",
                        station_config["station_id"],
                    )


def build_station_collectors(
    config: dict[str, Any] | None = None,
    plc_mode: str | None = None,
) -> list[StationCollector]:
    """Build collectors from explicit test config or the database source of truth."""
    from_database = config is None
    if from_database:
        config = load_database_plc_config()
    mode = (plc_mode or settings.PLC_MODE).strip().lower()
    adapters = {"mock": MockPLCAdapter, "siemens": SiemensS7Adapter}
    if mode not in adapters:
        raise ValueError(f"Unsupported PLC_MODE '{mode}'. Use mock or siemens.")
    adapter_factory = adapters[mode]
    collectors = []
    for plant in config["plants"]:
        for line in plant["lines"]:
            for station in line["stations"]:
                runner = StationRunner(plant, line, station, adapter_factory=adapter_factory)
                collectors.append(StationCollector(runner))
    if from_database:
        prepare_station_tables(config)
    return collectors
