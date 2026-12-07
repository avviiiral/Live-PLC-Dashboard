import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from core.services.production_inactivity import dispatch_due_station_status_notifications


class Command(BaseCommand):
    help = "Dispatch due station IDLE browser push notifications."

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=float, default=5.0, help="Seconds between checks (default: 5).")
        parser.add_argument("--once", action="store_true", help="Run one dispatch pass and exit.")

    def handle(self, *args, **options):
        interval = max(1.0, options["interval"])
        while True:
            close_old_connections()
            try:
                result = dispatch_due_station_status_notifications()
                if result["deliveries"] or result["due_episodes"]:
                    self.stdout.write(self.style.SUCCESS(
                        f"Station status push: {result['deliveries']} delivery(s), "
                        f"{result['due_episodes']} due episode(s)."
                    ))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"Station status push dispatch failed: {exc}"))
            finally:
                close_old_connections()
            if options["once"]:
                break
            time.sleep(interval)
