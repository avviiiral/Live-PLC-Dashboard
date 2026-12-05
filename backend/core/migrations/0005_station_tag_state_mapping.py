from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0004_station_analytics")]

    operations = [
        migrations.AddField(
            model_name="station",
            name="tag_state_mapping",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
