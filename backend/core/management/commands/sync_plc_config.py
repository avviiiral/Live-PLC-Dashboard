from django.core.management.base import BaseCommand, CommandError

from core.services.config_sync import sync_plc_config
from core.services.plc_config import PLCConfigError


class Command(BaseCommand):
    help = "Bootstrap the database hierarchy and initial PLC configuration from private JSON."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            stats = sync_plc_config(dry_run=options["dry_run"])
        except (PLCConfigError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("DRY RUN: database changes were rolled back."))
        else:
            self.stdout.write(self.style.SUCCESS("PLC configuration bootstrapped successfully."))
        for name, count in stats.items():
            self.stdout.write(f"{name}: {count}")
