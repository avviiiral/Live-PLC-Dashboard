from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0012_station_cycle_time_mode_backfill"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="station",
            constraint=models.CheckConstraint(
                condition=models.Q(cycle_time_mode="INHERIT", ideal_cycle_time_seconds__isnull=True)
                | models.Q(cycle_time_mode="CUSTOM", ideal_cycle_time_seconds__isnull=False),
                name="station_cycle_time_override_matches_mode",
            ),
        ),
    ]
