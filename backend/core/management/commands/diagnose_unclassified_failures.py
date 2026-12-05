"""Read-only diagnosis of failed events using station-configured PLC states."""
from django.core.management.base import BaseCommand, CommandError
from core.models import PLCTag, ProductionEvent, Station


class Command(BaseCommand):
    help = "Diagnose failed events against station-configured PLC state mappings."

    def add_arguments(self, parser):
        parser.add_argument("--station-id", required=True)
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        station_id = options["station_id"].strip()
        limit = options["limit"]
        if limit <= 0:
            raise CommandError("--limit must be positive.")
        try:
            station = Station.objects.get(station_id__iexact=station_id)
        except Station.DoesNotExist as exc:
            raise CommandError("Station was not found.") from exc
        except Station.MultipleObjectsReturned as exc:
            raise CommandError("Station identifier is ambiguous across lines.") from exc

        tags = list(PLCTag.objects.filter(
            plc__station=station, plc__is_active=True, is_active=True,
        ).exclude(role=PLCTag.TagRole.RESULT).select_related("plc"))
        events = ProductionEvent.objects.filter(
            station=station, result=ProductionEvent.Result.FAIL,
        ).select_related("plc").order_by("-occurred_at", "-id")[:limit]
        self.stdout.write(f"Station: {station.name} ({station.station_id})")
        self.stdout.write(f"State mapping: {station.tag_state_mapping or 'NOT CONFIGURED'}")
        self.stdout.write(f"Configured test tags: {len(tags)}")
        classified = 0
        names_by_plc = {}
        for tag in tags:
            names_by_plc.setdefault(tag.plc_id, set()).add(tag.name)
        for event in events:
            values = event.tag_values if isinstance(event.tag_values, dict) else {}
            reasons = [
                name for name in names_by_plc.get(event.plc_id, set())
                if name in values and not isinstance(values[name], bool)
                and station.tag_state_mapping.get(str(values[name]), "").strip().casefold() == "fail"
            ]
            if reasons:
                classified += 1
            else:
                self.stdout.write(
                    f"No configured failed test tag: event={event.event_uuid}, "
                    f"occurred_at={event.occurred_at.isoformat()}, plc={event.plc.plc_id}"
                )
        if not station.tag_state_mapping:
            self.stdout.write(self.style.WARNING(
                "Configure tag_state_mapping for this station before interpreting failure reasons."
            ))
        self.stdout.write(f"Classified failed events: {classified}")
