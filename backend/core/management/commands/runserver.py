import logging
import threading

from django.conf import settings
from django.contrib.staticfiles.management.commands.runserver import (
    Command as StaticFilesRunserverCommand,
)

from collector.services.collector_service import build_station_collectors

logger = logging.getLogger(__name__)


class Command(StaticFilesRunserverCommand):
    """
    Start configured PLC collectors alongside Django's development server.

    Django invokes inner_run() in the autoreloader child process, so the
    collectors are not duplicated by the development autoreloader.
    """

    def inner_run(self, *args, **options):
        stop_event = threading.Event()
        threads = []

        try:
            if settings.COLLECTION_ENABLED:
                collectors = build_station_collectors()

                for index, collector in enumerate(collectors, start=1):
                    thread = threading.Thread(
                        target=collector.run_forever,
                        kwargs={"stop_event": stop_event},
                        name=f"plc-collector-{index}",
                        daemon=True,
                    )
                    thread.start()
                    threads.append(thread)

                logger.info(
                    "Started %s PLC collector(s).",
                    len(threads),
                )
            else:
                logger.info(
                    "PLC collection is disabled by COLLECTION_ENABLED=false."
                )

            return super().inner_run(*args, **options)

        finally:
            if threads:
                logger.info("Stopping PLC collector threads...")
                stop_event.set()

                for thread in threads:
                    thread.join(timeout=5)

                still_running = [
                    thread.name for thread in threads if thread.is_alive()
                ]

                if still_running:
                    logger.warning(
                        "Collector threads did not stop within 5 seconds: %s",
                        ", ".join(still_running),
                    )
                else:
                    logger.info("All PLC collector threads stopped.")
