from django.db import transaction

from core.models import Plant, ProductionLine, Station, PLCDevice, PLCTag
from core.services.machine_state import parse_machine_state_config
from core.services.plc_config import load_plc_config
from core.services.station_tables import ensure_station_table


def sync_plc_config(dry_run: bool = False) -> dict[str, int]:
    """Bootstrap hierarchy and initial PLC configuration from the private JSON file.

    Runtime collection reads from the database. This command is retained only
    for initial migration/bootstrap and never deletes historical records.
    """
    config = load_plc_config()
    stats = {f"{kind}_{action}": 0 for kind in
             ("plants", "lines", "stations", "plcs", "tags")
             for action in ("created", "updated")}
    stats["station_tables_synced"] = 0

    with transaction.atomic():
        for plant_config in config["plants"]:
            plant, created = Plant.objects.update_or_create(
                plant_id=plant_config["plant_id"],
                defaults={"name": plant_config["plant_name"], "is_active": True},
            )
            stats[f"plants_{'created' if created else 'updated'}"] += 1
            for line_config in plant_config["lines"]:
                line, created = ProductionLine.objects.update_or_create(
                    plant=plant, line_id=line_config["line_id"],
                    defaults={"name": line_config["line_name"], "is_active": True},
                )
                stats[f"lines_{'created' if created else 'updated'}"] += 1
                for station_config in line_config["stations"]:
                    station, created = Station.objects.update_or_create(
                        production_line=line, station_id=station_config["station_id"],
                        defaults={
                            "name": station_config["station_name"],
                            "polling_interval_ms": station_config["polling_interval_ms"],
                            "reconnect_interval_ms": station_config["reconnect_interval_ms"],
                            "event_detection_config": station_config["event_detection"],
                            "is_active": True,
                        },
                    )
                    # Missing mappings in older private JSON preserve the
                    # database value; an explicit mapping remains authoritative.
                    if "tag_state_mapping" in station_config:
                        station.tag_state_mapping = station_config["tag_state_mapping"]
                        station.save(update_fields=["tag_state_mapping", "updated_at"])
                    elif created:
                        station.tag_state_mapping = {
                            "0": "NOT_TESTED", "1": "PASS", "2": "FAIL",
                        }
                        station.save(update_fields=["tag_state_mapping", "updated_at"])
                    if "machine_state" in station_config:
                        station.machine_state_config = parse_machine_state_config(station_config["machine_state"]) or {}
                        station.save(update_fields=["machine_state_config", "updated_at"])
                    stats[f"stations_{'created' if created else 'updated'}"] += 1
                    for plc_config in station_config["plcs"]:
                        plc, created = PLCDevice.objects.update_or_create(
                            station=station, plc_id=plc_config["plc_id"],
                            defaults={
                                "name": plc_config["name"],
                                "ip_address": plc_config["ip_address"],
                                "protocol": plc_config["protocol"],
                                "rack": plc_config["rack"], "slot": plc_config["slot"],
                                "is_active": True,
                            },
                        )
                        stats[f"plcs_{'created' if created else 'updated'}"] += 1
                        for tag_config in plc_config["tags"]:
                            tag = PLCTag.objects.filter(
                                plc=plc, name=tag_config["name"], is_active=True
                            ).first()
                            if tag:
                                for key in ("address", "data_type", "role"):
                                    setattr(tag, key, tag_config[key])
                                # Older private JSON files omit this option. Preserve an
                                # existing operator choice unless the config explicitly sets it.
                                if "include_in_failure_analysis" in tag_config:
                                    tag.include_in_failure_analysis = tag_config["include_in_failure_analysis"]
                                tag.save()
                                created_tag = False
                            else:
                                PLCTag.objects.create(
                                    plc=plc, name=tag_config["name"],
                                    address=tag_config["address"],
                                    data_type=tag_config["data_type"],
                                    role=tag_config["role"],
                                    include_in_failure_analysis=tag_config.get("include_in_failure_analysis", True),
                                    is_active=True,
                                )
                                created_tag = True
                            stats[f"tags_{'created' if created_tag else 'updated'}"] += 1
                    # Rolled back together with everything else on --dry-run.
                    ensure_station_table(station)
                    stats["station_tables_synced"] += 1
        if dry_run:
            transaction.set_rollback(True)
    return stats
