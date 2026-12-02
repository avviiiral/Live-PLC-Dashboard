import logging
import threading
import time
from typing import Any, Callable

from django.conf import settings

from collector.adapters.mock_plc import MockPLCAdapter
from collector.adapters.siemens_s7 import SiemensS7Adapter
from collector.services.event_persistence import save_production_event
from collector.services.station_runner import StationRunner
from core.services.database_plc_config import load_database_plc_config

logger = logging.getLogger(__name__)


class StationCollector:
    """Continuous polling and event delivery for one configured station."""

    def __init__(self, runner: StationRunner, save_event: Callable = save_production_event):
        self.runner = runner
        self.save_event = save_event
        self.pending_events = {}
        self.polling_interval_seconds = runner.polling_interval_ms / 1000

    def _deliver_pending(self) -> int:
        delivered = 0
        for event_uuid, event in list(self.pending_events.items()):
            try:
                self.save_event(event)
                self.pending_events.pop(event_uuid, None)
                delivered += 1
                logger.info(
                    "Production event delivered: station=%s plc=%s result=%s event_uuid=%s",
                    event.station_id, event.plc_id, event.result, event.event_uuid,
                )
            except Exception:
                logger.exception(
                    "Production event delivery failed; retaining for retry: event_uuid=%s",
                    event_uuid,
                )
        return delivered

    def poll_once(self) -> dict[str, int]:
        events = self.runner.poll_once()
        for event in events:
            self.pending_events.setdefault(event.event_uuid, event)
        delivered = self._deliver_pending()
        return {"detected": len(events), "pending": len(self.pending_events), "delivered": delivered}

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
            if self.pending_events:
                logger.error(
                    "Collector stopped with %s undelivered event(s) in memory for station %s.",
                    len(self.pending_events), self.runner.station_id,
                )
            self.runner.disconnect_all()
            logger.info("Collector stopped for station %s", self.runner.station_id)


def build_station_collectors(
    config: dict[str, Any] | None = None,
    plc_mode: str | None = None,
) -> list[StationCollector]:
    """Build collectors from explicit test config or the database source of truth."""
    if config is None:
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
    return collectors
