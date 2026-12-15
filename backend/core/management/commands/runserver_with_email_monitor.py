"""Run Django's development server together with the email notification monitor.

This is an explicit opt-in command. It avoids starting a long-running monitor from
AppConfig.ready(), which may execute in multiple worker processes or twice under
Django's development-server autoreload.
"""
import os
import signal
import subprocess
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = (
        "Run the Django development server and the email notification monitor "
        "as coordinated child processes."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "addrport",
            nargs="?",
            help="Optional address:port passed to runserver.",
        )
        parser.add_argument(
            "--no-email-monitor",
            action="store_true",
            help="Start only the Django development server.",
        )
        parser.add_argument(
            "--monitor-interval",
            type=float,
            default=None,
            help="Override the email monitor polling interval in seconds.",
        )
        parser.add_argument(
            "--noreload",
            action="store_true",
            help="Disable Django runserver's autoreloader.",
        )
        parser.add_argument(
            "--skip-checks",
            action="store_true",
            help="Skip Django system checks for runserver.",
        )

    def handle(self, *args, **options):
        if options["monitor_interval"] is not None and options["monitor_interval"] < 1:
            raise CommandError("--monitor-interval must be at least one second.")

        monitor_enabled = (
            not options["no_email_monitor"]
            and (
                getattr(settings, "STATION_IDLE_EMAIL_ENABLED", False)
                or getattr(settings, "PLC_DISCONNECTION_EMAIL_ENABLED", False)
                or getattr(settings, "CALIBRATION_PER_PIECE_EMAIL_ENABLED", False)
            )
        )

        if not monitor_enabled and not options["no_email_monitor"]:
            self.stdout.write(self.style.WARNING(
                "Email notifications are disabled in settings; starting runserver only."
            ))

        server_command = [sys.executable, "manage.py", "runserver"]
        if options["addrport"]:
            server_command.append(options["addrport"])
        if options["noreload"]:
            server_command.append("--noreload")
        if options["skip_checks"]:
            server_command.append("--skip-checks")

        monitor_command = [sys.executable, "manage.py", "run_email_monitor"]
        if options["monitor_interval"] is not None:
            monitor_command.extend(["--interval", str(options["monitor_interval"])])

        children = []
        stopping = False

        def stop_children():
            nonlocal stopping
            if stopping:
                return
            stopping = True

            for process in reversed(children):
                if process.poll() is None:
                    process.terminate()

            deadline = time.monotonic() + 10
            for process in reversed(children):
                if process.poll() is None:
                    remaining = max(0, deadline - time.monotonic())
                    try:
                        process.wait(timeout=remaining)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()

        previous_handlers = {}

        def handle_signal(signum, frame):
            stop_children()

        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, handle_signal)

            if monitor_enabled:
                monitor = subprocess.Popen(monitor_command)
                children.append(monitor)
                self.stdout.write(self.style.SUCCESS(
                    f"Email monitor started (PID {monitor.pid})."
                ))

            server = subprocess.Popen(server_command)
            children.append(server)
            self.stdout.write(self.style.SUCCESS(
                f"Django development server started (PID {server.pid})."
            ))

            while True:
                for process in children:
                    return_code = process.poll()
                    if return_code is not None:
                        if process is server:
                            if return_code:
                                raise CommandError(
                                    f"Django runserver exited with code {return_code}."
                                )
                            return
                        raise CommandError(
                            f"Email monitor exited unexpectedly with code {return_code}."
                        )
                time.sleep(0.5)
        except KeyboardInterrupt:
            self.stdout.write("\\nStopping Django server and email monitor...")
        finally:
            stop_children()
            for sig, previous in previous_handlers.items():
                signal.signal(sig, previous)
