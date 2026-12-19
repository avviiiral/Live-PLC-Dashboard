from django.db import transaction

from core.models import (
    Plant,
    ProductionLine,
    Station,
    PLCDevice,
    PLCTag,
    ProductionEvent,
)
from core.services.station_tables import (
    ensure_station_table,
    insert_station_rows,
    station_row_from_event,
)


class EventPersistenceError(Exception):
    """Raised when a detected production event cannot be stored."""


def _resolve_hierarchy(event):
    """Check Plant -> ProductionLine -> Station -> PLCDevice before inserting."""
    try:
        plant = Plant.objects.get(plant_id=event.plant_id)
        line = ProductionLine.objects.get(plant=plant, line_id=event.line_id)
        station = Station.objects.get(production_line=line, station_id=event.station_id)
        plc = PLCDevice.objects.get(station=station, plc_id=event.plc_id)
    except (
        Plant.DoesNotExist,
        ProductionLine.DoesNotExist,
        Station.DoesNotExist,
        PLCDevice.DoesNotExist,
    ) as exc:
        raise EventPersistenceError(
            "The event references an unknown or inconsistent "
            "plant, line, station or PLC configuration."
        ) from exc
    return plant, line, station, plc


def _failure_tag_config_snapshot(plc):
    """Capture result and measurement metadata from the emitting PLC."""
    station_config = plc.station.event_detection_config
    station_config = station_config if isinstance(station_config, dict) else {}
    configured_result_mapping = station_config.get("result_mapping", {})
    measurement_result_mapping = station_config.get("measurement_result_mapping", {})
    snapshot = {
        "_meta": {
            "measurement_result_mapping": (
                measurement_result_mapping
                if isinstance(measurement_result_mapping, dict)
                else {}
            )
        },}
    tags = PLCTag.objects.filter(
        plc=plc,
        is_active=True,
        role__in=(PLCTag.TagRole.RESULT, PLCTag.TagRole.MEASUREMENT),
    ).order_by("id").values_list(
        "name", "role", "include_in_failure_analysis", "state_mapping"
    )
    for name, role, include, mapping in tags:
        tag_mapping = mapping if isinstance(mapping, dict) else {}
        if role == PLCTag.TagRole.RESULT and not tag_mapping:
            tag_mapping = (
                configured_result_mapping
                if isinstance(configured_result_mapping, dict)
                else {}
            )
        snapshot[name] = {
            "role": role,
            "include": include if role == PLCTag.TagRole.MEASUREMENT else False,
            "state_mapping": tag_mapping if role == PLCTag.TagRole.RESULT else {},
        }
    return snapshot


def save_production_event(event):
    """
    Persist a detected event exactly once using its stable UUID.

    The event is written to the central ``ProductionEvent`` ledger and to the
    station's dedicated physical table in one transaction. Both writes are
    keyed by ``event_uuid``: the ledger uses get_or_create and the station
    table uses INSERT ... ON CONFLICT DO NOTHING, so retrying an event never
    duplicates it in either place, and a retry after a station-table failure
    completes the missing row.
    """
    plant, line, station, plc = _resolve_hierarchy(event)

    if event.result not in {
        ProductionEvent.Result.PASS,
        ProductionEvent.Result.FAIL,
    }:
        raise EventPersistenceError(
            f"Unsupported production result: {event.result}"
        )

    # Schema changes (if any) are committed first in their own transaction;
    # this is a no-op when the table already matches the configuration.
    schema = ensure_station_table(station)

    with transaction.atomic():
        production_event, created = ProductionEvent.objects.get_or_create(
            event_uuid=event.event_uuid,
            defaults={
                "plant": plant,
                "production_line": line,
                "station": station,
                "plc": plc,
                "result": event.result,
                "occurred_at": event.occurred_at,
                "tag_values": event.tag_values,
                "failure_tag_config_snapshot": _failure_tag_config_snapshot(plc),
                "cycle_start_at": getattr(event, "cycle_start_at", None),
                "cycle_time_seconds": getattr(event, "cycle_time_seconds", None),
            },
        )
        if production_event.station_id != station.pk:
            raise EventPersistenceError(
                f"Event {event.event_uuid} is already stored for a different station."
            )
        insert_station_rows(schema, [station_row_from_event(schema, production_event)])

    return production_event, created
