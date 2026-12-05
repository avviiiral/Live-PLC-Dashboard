"""Read-only PLC signal monitor using the active database configuration.

Run from the backend directory:
    python manage.py monitor_cycle_signals --station-id MIDDLE-TESTING
    python manage.py monitor_cycle_signals --station-id MIDDLE-TESTING --duration 300 --interval 0.2

PLC addresses, names, rack/slot and tag definitions are loaded from the database.
No PLC IPs or station-specific values belong in .env or in this command.
The command monitors only the selected station, with each configured active PLC
polled in its own thread. It reads the configured result tag and MW438 (when
present in that PLC's active tag configuration); it never writes to a PLC.
Stop the normal collector before running to avoid duplicate S7 sessions.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from django.core.management.base import BaseCommand, CommandError
from snap7 import Area, Client

from core.services.database_plc_config import (
    DatabasePLCConfigError,
    load_database_plc_config,
)


def byte_offset(address: str) -> int:
    value = address.strip().upper()
    if not value.startswith("MW") or not value[2:].isdigit():
        raise ValueError(f"Expected an MW word address, received {address!r}.")
    return int(value[2:])


def read_int16(client: Client, offset: int) -> int:
    raw = client.read_area(Area.MK, 0, offset, 2)
    if len(raw) != 2:
        raise IOError(f"Expected 2 bytes at MW{offset}; received {len(raw)}.")
    return int.from_bytes(raw, byteorder="big", signed=True)


def monitor_plc(plc: dict, result_address: str, start_address: str | None,
                duration: float, interval: float, stop_event: threading.Event) -> None:
    client = Client()
    name = plc["name"]
    ip = plc["ip_address"]
    try:
        client.connect(ip, plc["rack"], plc["slot"])
        if not client.get_connected():
            raise ConnectionError("Snap7 did not establish a connection.")
        result_offset = byte_offset(result_address)
        start_offset = byte_offset(start_address) if start_address else None
        print(f"[{name}] Connected ({ip}); result={result_address}, "
              f"start={start_address or 'not configured'}", flush=True)

        previous = None
        started = time.monotonic()
        while not stop_event.is_set() and time.monotonic() - started < duration:
            result_value = read_int16(client, result_offset)
            start_value = read_int16(client, start_offset) if start_offset is not None else None
            current = (result_value, start_value)
            if current != previous:
                observed = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                print(f"[{observed}] [{name}] "
                      f"elapsed={time.monotonic() - started:.3f}s "
                      f"{result_address}={result_value} "
                      f"{(start_address + '=' + str(start_value)) if start_address else ''}",
                      flush=True)
                previous = current
            stop_event.wait(interval)
    except Exception as exc:
        print(f"[{name}] ERROR: {type(exc).__name__}: {exc}", flush=True)
    finally:
        try:
            if client.get_connected():
                client.disconnect()
        except Exception as exc:
            print(f"[{name}] Disconnect warning: {exc}", flush=True)
        print(f"[{name}] Monitoring finished.", flush=True)


class Command(BaseCommand):
    help = "Read-only monitor of configured PLC result/start signal transitions."

    def add_arguments(self, parser):
        parser.add_argument("--station-id", required=True,
                            help="Database station_id to monitor (for example MIDDLE-TESTING).")
        parser.add_argument("--duration", type=float, default=300.0,
                            help="Monitoring duration in seconds (default: 300).")
        parser.add_argument("--interval", type=float, default=0.2,
                            help="Polling interval in seconds (default: 0.2).")

    def handle(self, *args, **options):
        duration = options["duration"]
        interval = options["interval"]
        if duration <= 0 or interval <= 0:
            raise CommandError("--duration and --interval must be positive.")

        try:
            config = load_database_plc_config()
        except DatabasePLCConfigError as exc:
            raise CommandError(str(exc)) from exc

        selected = []
        target_id = options["station_id"].strip().casefold()
        for plant in config["plants"]:
            for line in plant["lines"]:
                for station in line["stations"]:
                    if station["station_id"].casefold() != target_id:
                        continue
                    detection = station["event_detection"]
                    trigger_name = detection["trigger_tag"]
                    for plc in station["plcs"]:
                        tags = {tag["name"]: tag for tag in plc["tags"]}
                        result_tag = tags.get(trigger_name)
                        if result_tag is None:
                            raise CommandError(
                                f"{plc['plc_id']} at {station['station_id']} "
                                f"does not have active trigger tag {trigger_name!r}."
                            )
                        start_tag = next(
                            (tag for tag in plc["tags"]
                             if tag["address"].strip().upper() == "MW438"
                             or tag["name"].casefold() in {"start_time", "start_time_mw438"}),
                            None,
                        )
                        selected.append((plc, result_tag["address"],
                                         start_tag["address"] if start_tag else None))
        if not selected:
            raise CommandError(
                f"No active PLCs found for station_id={options['station_id']!r}. "
                "Check the station ID and active database configuration."
            )

        self.stdout.write(
            f"Monitoring {len(selected)} active PLC(s) for station "
            f"{options['station_id']} for {duration:g}s. Read-only; stop collector first."
        )
        stop_event = threading.Event()
        threads = [
            threading.Thread(
                target=monitor_plc,
                args=(plc, result_address, start_address, duration, interval, stop_event),
                name=f"monitor-{plc['plc_id']}",
                daemon=True,
            )
            for plc, result_address, start_address in selected
        ]
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        except KeyboardInterrupt:
            self.stdout.write("Stopping PLC monitors...")
            stop_event.set()
            for thread in threads:
                thread.join(timeout=5)
