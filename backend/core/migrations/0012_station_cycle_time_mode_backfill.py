from django.db import migrations


def mark_configured_stations_custom(apps, schema_editor):
    """Stations that already have their own ideal cycle time keep it as a CUSTOM override.

    Stations without one stay INHERIT; no cycle time is invented for them.
    """
    Station = apps.get_model("core", "Station")
    Station.objects.filter(ideal_cycle_time_seconds__isnull=False).update(cycle_time_mode="CUSTOM")


def mark_all_inherit(apps, schema_editor):
    apps.get_model("core", "Station").objects.update(cycle_time_mode="INHERIT")


class Migration(migrations.Migration):
    # Data change in its own migration so PostgreSQL never mixes it with ALTER TABLE.
    dependencies = [
        ("core", "0011_production_schedule"),
    ]

    operations = [
        migrations.RunPython(mark_configured_stations_custom, mark_all_inherit),
    ]
