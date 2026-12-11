import hashlib
import os
import tempfile
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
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

    def _acquire_process_lock(self):
        """Prevent a second monitor process on this machine from running for this checkout."""
        from django.conf import settings

        key = hashlib.sha256(str(Path(settings.BASE_DIR).resolve()).encode("utf-8")).hexdigest()[:16]
        lock_path = Path(tempfile.gettempdir()) / f"iiot-email-monitor-{key}.lock"
        handle = lock_path.open("a+b")
        handle.seek(0)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise CommandError(
                "Another run_email_monitor process already holds the local process lock."
            ) from exc
        return handle

    @staticmethod
    def _release_process_lock(handle):
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    def handle(self, *args, **options):
        from django.conf import settings

        interval = options["interval"]
        if interval is None:
            interval = settings.EMAIL_MONITOR_INTERVAL_SECONDS
        if interval < 1:
            raise CommandError("--interval must be at least one second.")

        lock_handle = self._acquire_process_lock()
        try:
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
        finally:
            self._release_process_lock(lock_handle)
