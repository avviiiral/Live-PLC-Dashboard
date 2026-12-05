from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0005_station_tag_state_mapping")]

    operations = [
        migrations.AddField(
            model_name="plctag",
            name="include_in_failure_analysis",
            field=models.BooleanField(default=True),
        ),
    ]
