import logging
import os
import subprocess
import sys

from django.conf import settings
from django.contrib.staticfiles.management.commands.runserver import (
    Command as StaticFilesRunserverCommand,
)

from collector.services.runtime import collector_runtime

logger = logging.getLogger(__name__)


class Command(StaticFilesRunserverCommand):
    """Run Django with the configured PLC collector and email monitor runtimes.

    Django's autoreloader starts a watcher process and a serving child process.
    Starting long-lived services in inner_run ensures they run only in the
    serving process, not twice in the autoreloader parent.
    """

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            "--no-email-monitor",
            action="store_true",
            help="Disable automatic email monitoring for this runserver process.",
        )
        parser.add_argument(
            "--email-monitor-interval",
            type=float,
            default=None,
            help="Override the email monitor polling interval in seconds.",
        )

    def inner_run(self, *args, **options):
        monitor_enabled = (
            not options.get("no_email_monitor", False)
            and (
                getattr(settings, "STATION_IDLE_EMAIL_ENABLED", False)
                or getattr(settings, "PLC_DISCONNECTION_EMAIL_ENABLED", False)
                or getattr(settings, "CALIBRATION_PER_PIECE_EMAIL_ENABLED", False)
            )
        )
        monitor_process = None
        collector_started = False

        try:
            collector_runtime.start(enabled=settings.COLLECTION_ENABLED)
            collector_started = True

            if monitor_enabled:
                interval = options.get("email_monitor_interval")
                if interval is not None and interval < 1:
                    raise ValueError("--email-monitor-interval must be at least one second.")

                monitor_command = [
                    sys.executable,
                    "manage.py",
                    "run_email_monitor",
                ]
                if interval is not None:
                    monitor_command.extend(["--interval", str(interval)])

                monitor_process = subprocess.Popen(monitor_command)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Email monitor started (PID {monitor_process.pid})."
                    )
                )
            elif not options.get("no_email_monitor", False):
                self.stdout.write(
                    self.style.WARNING(
                        "Email monitor is disabled in settings; runserver will start without it."
                    )
                )

            return super().inner_run(*args, **options)
        except Exception:
            logger.exception("Django runserver could not start its background services.")
            raise
        finally:
            if monitor_process is not None and monitor_process.poll() is None:
                monitor_process.terminate()
                try:
                    monitor_process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    monitor_process.kill()
                    monitor_process.wait()

            if collector_started:
                collector_runtime.stop()
