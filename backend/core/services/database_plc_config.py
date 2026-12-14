from core.models import Station


class DatabasePLCConfigError(Exception):
    """Raised when active PLC configuration cannot be loaded from the database."""


def load_database_plc_config():
    stations = (
        Station.objects.filter(
            is_active=True,
            production_line__is_active=True,
            production_line__plant__is_active=True,
        )
        .select_related("production_line__plant")
        .prefetch_related("plcs__tags")
        .order_by("id")
    )
    plants_by_id = {}
    for station in stations:
        active_plcs = []
        for plc in station.plcs.all():
            if not plc.is_active:
                continue
            tags = [
                {
                    "name": tag.name, "address": tag.address,
                    "data_type": tag.data_type, "role": tag.role,
                    "include_in_failure_analysis": tag.include_in_failure_analysis,
                    "state_mapping": tag.state_mapping,
                }
                for tag in plc.tags.all() if tag.is_active
            ]
            if not tags:
                raise DatabasePLCConfigError(
                    f"Active PLC {plc.plc_id} at station {station.station_id} has no active tags."
                )
            active_plcs.append({
                "plc_id": plc.plc_id, "name": plc.name,
                "ip_address": str(plc.ip_address), "protocol": plc.protocol,
                "rack": plc.rack, "slot": plc.slot, "tags": tags,
            })
        if not active_plcs:
            continue
        detection = dict(station.event_detection_config or {})
        detection.setdefault("result_polling_interval_ms", 200)
        detection.setdefault("idle_threshold_seconds", 60)
        required = {"trigger_tag", "active_values", "rearm_value", "result_mapping"}
        if not required.issubset(detection):
            raise DatabasePLCConfigError(
                f"Station {station.station_id} has incomplete event-detection configuration."
            )
        plant = station.production_line.plant
        line = station.production_line
        if plant.pk not in plants_by_id:
            plants_by_id[plant.pk] = {
                "plant_id": plant.plant_id, "plant_name": plant.name, "lines": []
            }
        plant_config = plants_by_id[plant.pk]
        line_config = next(
            (item for item in plant_config["lines"] if item["line_id"] == line.line_id),
            None,
        )
        if line_config is None:
            line_config = {"line_id": line.line_id, "line_name": line.name, "stations": []}
            plant_config["lines"].append(line_config)
        line_config["stations"].append({
            "station_id": station.station_id, "station_name": station.name,
            "polling_interval_ms": station.polling_interval_ms,
            "reconnect_interval_ms": station.reconnect_interval_ms,
            "event_detection": detection, "tag_state_mapping": station.tag_state_mapping,
            "machine_state": station.machine_state_config,
            "plcs": active_plcs,
        })
    config = {"schema_version": 1, "plants": list(plants_by_id.values())}
    if not config["plants"]:
        raise DatabasePLCConfigError(
            "No active PLC configurations found in the database. Import PLCs before starting collection."
        )
    return config
