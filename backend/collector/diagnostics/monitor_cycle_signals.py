"""Read-only diagnostic for the Middle Testing cycle-time source signals.

Run from the backend directory:
    python -m collector.diagnostics.monitor_cycle_signals --duration 300 --interval 0.2

Required backend/.env entries:
    PLC_1_IP=192.168.1.1
    PLC_2_IP=192.168.1.5

The utility reads only marker words MW3112 and MW438. It never writes to a PLC.
Each PLC is monitored in its own thread so both transition sequences are captured
against the same wall-clock window. Stop the normal collector before running this
utility to avoid opening duplicate S7 sessions to the same PLCs.
"""
from __future__ import annotations

import argparse
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from snap7 import Area, Client


def read_int16(client: Client, byte_offset: int) -> int:
    raw = client.read_area(Area.MK, 0, byte_offset, 2)
    if len(raw) != 2:
        raise IOError(
            f"Expected 2 bytes at MW{byte_offset}; received {len(raw)} bytes."
        )
    return int.from_bytes(raw, byteorder="big", signed=True)


def monitor_plc(
    plc_name: str,
    ip_address: str,
    duration: float,
    interval: float,
    stop_event: threading.Event,
) -> None:
    client = Client()
    previous: tuple[int, int] | None = None
    started = time.monotonic()
    print(f"[{plc_name}] Connecting to {ip_address}", flush=True)

    try:
        client.connect(ip_address, 0, 1)
        if not client.get_connected():
            raise ConnectionError("Snap7 did not establish a connection.")

        print(
            f"[{plc_name}] Connected; watching MW3112 and MW438 "
            f"for {duration:g}s.",
            flush=True,
        )

        while not stop_event.is_set() and time.monotonic() - started < duration:
            observed_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            result = read_int16(client, 3112)
            start_word = read_int16(client, 438)
            current = (result, start_word)

            if current != previous:
                print(
                    f"[{observed_at}] [{plc_name}] "
                    f"elapsed={time.monotonic() - started:.3f}s "
                    f"MW3112_Result={result} MW438_Start_Time={start_word}",
                    flush=True,
                )
                previous = current

            stop_event.wait(interval)

    except Exception as exc:
        print(f"[{plc_name}] ERROR: {type(exc).__name__}: {exc}", flush=True)
    finally:
        try:
            if client.get_connected():
                client.disconnect()
        except Exception as exc:
            print(f"[{plc_name}] Disconnect warning: {exc}", flush=True)
        print(f"[{plc_name}] Monitoring finished.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only PLC cycle-signal transition monitor."
    )
    parser.add_argument("--duration", type=float, default=300.0,
                        help="Monitoring duration in seconds per PLC (default: 300).")
    parser.add_argument("--interval", type=float, default=0.2,
                        help="Polling interval in seconds (default: 0.2).")
    args = parser.parse_args()

    if args.duration <= 0 or args.interval <= 0:
        parser.error("--duration and --interval must both be positive.")

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    plcs = [
        ("PLC_1", os.getenv("PLC_1_IP")),
        ("PLC_2", os.getenv("PLC_2_IP")),
    ]
    missing = [name for name, ip in plcs if not ip]
    if missing:
        parser.error(
            "Missing .env IP setting(s): "
            + ", ".join(f"{name}_IP" for name in missing)
        )

    stop_event = threading.Event()
    threads = [
        threading.Thread(
            target=monitor_plc,
            args=(name, ip, args.duration, args.interval, stop_event),
            name=f"monitor-{name}",
            daemon=True,
        )
        for name, ip in plcs
    ]

    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    except KeyboardInterrupt:
        print("Stopping monitors...", flush=True)
        stop_event.set()
        for thread in threads:
            thread.join(timeout=5)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
