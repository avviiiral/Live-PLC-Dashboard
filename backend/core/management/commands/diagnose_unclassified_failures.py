"""Explain why recent FAIL events have no recognized NG test tag.

Run from backend:
    python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING
    python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING --limit 99

Read-only: this command inspects ProductionEvent.tag_values and the station's
active PLC tag configuration. It does not modify database or PLC data.
"""
from __future__ import annotations

import re
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from core.models import PLCTag, ProductionEvent, Station


FAILURE_TESTS = (
    ("coil_short", "Coil Short"),
    ("continuity_on", "Continuity ON"),
    ("aging_test", "Aging Test"),
    ("coil_to_cont_com", "Coil to Cont COM"),
    ("coil_to_cont_no", "Coil to Cont NO"),
    ("pull_in", "Pull-In"),
    ("drop_out_v", "Drop-Out V"),
    ("coil_resistance", "Coil Resistance"),
)


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def recognized_reasons(tag_values: dict) -> list[str]:
    reasons = []
    for name, value in tag_values.items():
        if isinstance(value, bool) or value != 2:
            continue
        normalized = normalize(str(name))
        for code, _label in FAILURE_TESTS:
            if normalized.startswith(normalize(code)):
                reasons.append(code)
                break
    return sorted(set(reasons))


class Command(BaseCommand):
    help = "Diagnose failed production events without recognized NG test tags."

    def add_arguments(self, parser):
        parser.add_argument("--station-id", required=True,
                            help="Database station_id, e.g. MIDDLE-TESTING.")
        parser.add_argument("--limit", type=int, default=99,
                            help="Number of latest failed events to inspect (default: 99).")

    def handle(self, *args, **options):
        station_id = options["station_id"].strip()
        limit = options["limit"]
        if limit <= 0:
            raise CommandError("--limit must be positive.")

        try:
            station = Station.objects.get(station_id__iexact=station_id)
        except Station.DoesNotExist as exc:
            raise CommandError(f"Station {station_id!r} was not found.") from exc
        except Station.MultipleObjectsReturned as exc:
            raise CommandError(
                f"Station ID {station_id!r} is not unique across lines; "
                "use a unique station_id or narrow the command."
            ) from exc

        configured_tags = list(
            PLCTag.objects.filter(plc__station=station, plc__is_active=True, is_active=True)
            .select_related("plc").order_by("plc__name", "id")
        )
        configured_names = {tag.name for tag in configured_tags}
        events = list(
            ProductionEvent.objects.filter(station=station, result=ProductionEvent.Result.FAIL)
            .select_related("plc").order_by("-occurred_at", "-id")[:limit]
        )

        if not events:
            self.stdout.write(self.style.WARNING("No FAIL events found for this station."))
            return

        self.stdout.write(f"Station: {station.name} ({station.station_id})")
        self.stdout.write(f"PLC configuration: {len(configured_tags)} active tags across "
                          f"{len({tag.plc_id for tag in configured_tags})} active PLC(s)")
        self.stdout.write(f"Inspected latest failed events: {len(events)}")

        configured_by_plc = {}
        for tag in configured_tags:
            configured_by_plc.setdefault(tag.plc_id, set()).add(tag.name)

        event_key_counts = Counter()
        value_counts = Counter()
        reason_counts = Counter()
        missing_reason_events = []
        configured_tag_missing_events = 0

        for event in events:
            values = event.tag_values if isinstance(event.tag_values, dict) else {}
            event_key_counts.update(values.keys())
            for key, value in values.items():
                value_counts[(str(key), str(value))] += 1
            reasons = recognized_reasons(values)
            reason_counts.update(reasons)
            missing_keys = sorted(configured_by_plc.get(event.plc_id, set()) - set(values))
            if missing_keys:
                configured_tag_missing_events += 1
            if not reasons:
                missing_reason_events.append((event, values, missing_keys))

        self.stdout.write("")
        self.stdout.write("Configured failure-test tag candidates:")
        for code, label in FAILURE_TESTS:
            candidates = [
                tag for tag in configured_tags
                if normalize(tag.name).startswith(normalize(code))
            ]
            names = ", ".join(f"{tag.name} ({tag.address}, {tag.plc.name})" for tag in candidates)
            self.stdout.write(f"  {label}: {names or 'NOT CONFIGURED'}")

        self.stdout.write("")
        self.stdout.write(f"Events missing at least one configured active tag: "
                          f"{configured_tag_missing_events}/{len(events)}")
        self.stdout.write(f"Events with no recognized NG reason: "
                          f"{len(missing_reason_events)}/{len(events)}")
        self.stdout.write("Recognized reason counts in inspected events:")
        for code, label in FAILURE_TESTS:
            self.stdout.write(f"  {label}: {reason_counts.get(code, 0)}")

        self.stdout.write("")
        self.stdout.write("Most common saved tag names and values:")
        for (name, value), count in value_counts.most_common(100):
            self.stdout.write(f"  {name}={value}: {count} occurrence(s)")

        self.stdout.write("")
        self.stdout.write("Unclassified failed event samples:")
        for event, values, missing_keys in missing_reason_events[:20]:
            self.stdout.write(
                f"  {event.occurred_at.isoformat()} | PLC={event.plc.plc_id} "
                f"| UUID={event.event_uuid}"
            )
            self.stdout.write(f"    saved tag_values={values}")
            if missing_keys:
                self.stdout.write(f"    configured active tags absent from event={missing_keys}")

        self.stdout.write("")
        self.stdout.write(
            "Interpretation: if configured failure tags are absent from saved tag_values, "
            "inspect PLC tag configuration/collector read payload. If present but values "
            "are not 2, verify PLC NG encoding. If present with value 2 but unrecognized, "
            "the analytics tag-name mapping needs correction."
        )
