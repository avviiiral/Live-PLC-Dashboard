from django.db import migrations, models
import django.db.models.deletion


def backfill_station_maintenance(apps, schema_editor):
    Station = apps.get_model("core", "Station")
    Maintenance = apps.get_model("core", "StationMaintenanceInterval")
    for station in Station.objects.exclude(maintenance_started_at__isnull=True).iterator():
        if station.maintenance_until and station.maintenance_until <= station.maintenance_started_at:
            continue
        Maintenance.objects.create(
            station_id=station.pk,
            started_at=station.maintenance_started_at,
            ended_at=station.maintenance_until,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0013_station_cycle_time_mode_constraint"),
    ]

    operations = [
        migrations.CreateModel(
            name="StationMaintenanceInterval",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("started_at", models.DateTimeField()),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("station", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="maintenance_intervals",
                    to="core.station",
                )),
            ],
            options={
                "ordering": ["-started_at", "-id"],
                "indexes": [
                    models.Index(fields=["station", "started_at"], name="maintenance_station_start_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("station",),
                        condition=models.Q(ended_at__isnull=True),
                        name="one_open_maintenance",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(ended_at__isnull=True) | models.Q(ended_at__gt=models.F("started_at")),
                        name="maintenance_end_after_start",
                    ),
                ],
            },
        ),
        migrations.RunPython(backfill_station_maintenance, migrations.RunPython.noop),
    ]
