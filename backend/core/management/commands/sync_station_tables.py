from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from core.models import Station
from core.services.station_tables import (
    StationTableError,
    backfill_station_table,
    ensure_station_table,
)


class Command(BaseCommand):
    help = (
        "Create or extend the physical per-station production tables from the active "
        "PLC configuration. Idempotent; never drops tables or columns."
    )

    def add_arguments(self, parser):
        parser.add_argument("--station-id", type=int, help="Database id of a single station.")
        parser.add_argument(
            "--include-inactive", action="store_true",
            help="Also synchronize inactive stations (their tables are never dropped).",
        )
        parser.add_argument(
            "--backfill", action="store_true",
            help="Copy existing ProductionEvent ledger rows into the station tables (duplicates are skipped).",
        )

    def handle(self, *args, **options):
        stations = Station.objects.select_related("production_line__plant").order_by("id")
        if options["station_id"] is not None:
            stations = stations.filter(pk=options["station_id"])
            if not stations.exists():
                raise CommandError(f"Station {options['station_id']} does not exist.")
        elif not options["include_inactive"]:
            stations = stations.filter(
                is_active=True, production_line__is_active=True,
                production_line__plant__is_active=True,
            )
        for station in stations:
            try:
                schema = ensure_station_table(station)
                active = sum(1 for column in schema.columns if column.is_active)
                line = f"{station} -> {schema.table_name} ({active} active tag columns, {len(schema.columns)} total)"
                if options["backfill"]:
                    scanned = backfill_station_table(station)
                    line += f"; backfilled from {scanned} ledger event(s)"
            except StationTableError as exc:
                raise CommandError(f"{station}: {exc}") from exc
            except DatabaseError as exc:
                raise CommandError(f"{station}: database error: {exc}") from exc
            self.stdout.write(self.style.SUCCESS(line))
