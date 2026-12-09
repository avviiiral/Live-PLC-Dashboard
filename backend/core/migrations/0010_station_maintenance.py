from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0009_station_status_push"),
    ]

    operations = [
        migrations.AddField(
            model_name="station",
            name="maintenance_started_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="station",
            name="maintenance_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
