from django.db import transaction

from core.models import (
    Plant,
    ProductionLine,
    Station,
    PLCDevice,
    ProductionEvent,
)


class EventPersistenceError(Exception):
    """Raised when a detected production event cannot be stored."""


@transaction.atomic
def save_production_event(event):
    """
    Persist a detected event exactly once using its stable UUID.

    The hierarchy is checked before inserting:
    Plant -> ProductionLine -> Station -> PLCDevice.
    """

    try:
        plant = Plant.objects.get(plant_id=event.plant_id)
        line = ProductionLine.objects.get(
            plant=plant,
            line_id=event.line_id,
        )
        station = Station.objects.get(
            production_line=line,
            station_id=event.station_id,
        )
        plc = PLCDevice.objects.get(
            station=station,
            plc_id=event.plc_id,
        )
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

    if event.result not in {
        ProductionEvent.Result.PASS,
        ProductionEvent.Result.FAIL,
    }:
        raise EventPersistenceError(
            f"Unsupported production result: {event.result}"
        )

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
        },
    )

    return production_event, created
