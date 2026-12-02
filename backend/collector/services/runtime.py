import logging
import threading

from collector.services.collector_service import build_station_collectors

logger = logging.getLogger(__name__)


class CollectorRuntime:
    """Owns one in-process set of station collector threads."""

    def __init__(self):
        self._lock = threading.RLock()
        self._stop_event = None
        self._threads = []

    @property
    def is_running(self):
        with self._lock:
            return any(thread.is_alive() for thread in self._threads)

    def start(self, enabled=True):
        with self._lock:
            if not enabled:
                logger.info("PLC collection disabled; backend will run without collector threads.")
                return "disabled"
            if self.is_running:
                return "already_running"
            collectors = build_station_collectors()
            self._start_collectors(collectors)
            return "started"

    def _start_collectors(self, collectors):
        stop_event = threading.Event()
        threads = []
        try:
            for index, collector in enumerate(collectors, start=1):
                thread = threading.Thread(
                    target=collector.run_forever,
                    kwargs={"stop_event": stop_event},
                    name=f"plc-collector-{index}",
                    daemon=True,
                )
                thread.start()
                threads.append(thread)
        except Exception:
            stop_event.set()
            for thread in threads:
                thread.join(timeout=10)
            raise
        self._stop_event = stop_event
        self._threads = threads
        logger.info("Started %s database-configured station collector(s).", len(threads))

    def _stop_locked(self):
        if self._stop_event is None:
            return
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=10)
        still_running = [thread.name for thread in self._threads if thread.is_alive()]
        if still_running:
            raise RuntimeError(
                "Collector shutdown timed out; refusing to start duplicate threads: "
                + ", ".join(still_running)
            )
        self._stop_event = None
        self._threads = []
        logger.info("All PLC collector threads stopped.")

    def stop(self):
        with self._lock:
            self._stop_locked()
            return "stopped"

    def reload_if_running(self):
        with self._lock:
            if not self.is_running:
                return "not_running"
            collectors = build_station_collectors()
            self._stop_locked()
            self._start_collectors(collectors)
            logger.info("Collector configuration reloaded from database.")
            return "reloaded"


collector_runtime = CollectorRuntime()
