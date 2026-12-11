import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from core.services.email_monitor import dispatch_all_email_notifications


class Command(BaseCommand):
    help = "Run automated station idle and PLC disconnection email monitoring."

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=float,
            default=None,
            help="Polling interval in seconds (defaults to configured monitor interval).",
        )
        parser.add_argument("--once", action="store_true", help="Run one monitoring pass and exit.")

    def handle(self, *args, **options):
        from django.conf import settings

        interval = options["interval"]
        if interval is None:
            interval = settings.EMAIL_MONITOR_INTERVAL_SECONDS
        if interval < 1:
            raise ValueError("--interval must be at least one second.")

        self.stdout.write(self.style.SUCCESS(
            f"Email monitor started (interval={interval}s). Ctrl+C to stop."
        ))
        while True:
            close_old_connections()
            try:
                result = dispatch_all_email_notifications()
                self.stdout.write(str(result))
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"Email monitor pass failed: {exc}"))
            finally:
                close_old_connections()
            if options["once"]:
                break
            time.sleep(interval)
