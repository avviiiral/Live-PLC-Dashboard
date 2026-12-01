from django.db import transaction

from core.models import (
    Plant,
    ProductionLine,
    Station,
    PLCDevice,
    PLCTag,
)
from core.services.plc_config import load_plc_config


def sync_plc_config(dry_run: bool = False) -> dict[str, int]:
    """
    Synchronize the private PLC JSON configuration into the database.

    Existing records are updated by their stable configuration IDs.
    Records missing from JSON are not deleted or deactivated.
    """

    config = load_plc_config()

    stats = {
        "plants_created": 0,
        "plants_updated": 0,
        "lines_created": 0,
        "lines_updated": 0,
        "stations_created": 0,
        "stations_updated": 0,
        "plcs_created": 0,
        "plcs_updated": 0,
        "tags_created": 0,
        "tags_updated": 0,
    }

    with transaction.atomic():
        for plant_config in config["plants"]:
            plant, created = Plant.objects.update_or_create(
                plant_id=plant_config["plant_id"],
                defaults={
                    "name": plant_config["plant_name"],
                    "is_active": True,
                },
            )
            stats[f"plants_{'created' if created else 'updated'}"] += 1

            for line_config in plant_config["lines"]:
                line, created = ProductionLine.objects.update_or_create(
                    plant=plant,
                    line_id=line_config["line_id"],
                    defaults={
                        "name": line_config["line_name"],
                        "is_active": True,
                    },
                )
                stats[f"lines_{'created' if created else 'updated'}"] += 1

                for station_config in line_config["stations"]:
                    station, created = Station.objects.update_or_create(
                        production_line=line,
                        station_id=station_config["station_id"],
                        defaults={
                            "name": station_config["station_name"],
                            "polling_interval_ms": station_config[
                                "polling_interval_ms"
                            ],
                            "reconnect_interval_ms": station_config[
                                "reconnect_interval_ms"
                            ],
                            "event_detection_config": station_config[
                                "event_detection"
                            ],
                            "is_active": True,
                        },
                    )
                    stats[
                        f"stations_{'created' if created else 'updated'}"
                    ] += 1

                    for plc_config in station_config["plcs"]:
                        plc, created = PLCDevice.objects.update_or_create(
                            station=station,
                            plc_id=plc_config["plc_id"],
                            defaults={
                                "name": plc_config["name"],
                                "ip_address": plc_config["ip_address"],
                                "protocol": plc_config["protocol"],
                                "rack": plc_config["rack"],
                                "slot": plc_config["slot"],
                                "is_active": True,
                            },
                        )
                        stats[f"plcs_{'created' if created else 'updated'}"] += 1

                        for tag_config in plc_config["tags"]:
                            _, created = PLCTag.objects.update_or_create(
                                plc=plc,
                                name=tag_config["name"],
                                defaults={
                                    "address": tag_config["address"],
                                    "data_type": tag_config["data_type"],
                                    "role": tag_config["role"],
                                    "is_active": True,
                                },
                            )
                            stats[
                                f"tags_{'created' if created else 'updated'}"
                            ] += 1

        if dry_run:
            transaction.set_rollback(True)

    return stats
