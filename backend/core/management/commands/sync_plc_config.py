from django.core.management.base import BaseCommand, CommandError

from core.services.config_sync import sync_plc_config
from core.services.plc_config import PLCConfigError


class Command(BaseCommand):
    help = "Synchronize the private PLC JSON configuration into the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Validate synchronization without saving database changes.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]

        try:
            stats = sync_plc_config(dry_run=dry_run)
        except (PLCConfigError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        if dry_run:
            self.stdout.write(
                self.style.WARNING("DRY RUN: database changes were rolled back.")
            )
        else:
            self.stdout.write(
                self.style.SUCCESS("PLC configuration synchronized successfully.")
            )

        for name, count in stats.items():
            self.stdout.write(f"{name}: {count}")
