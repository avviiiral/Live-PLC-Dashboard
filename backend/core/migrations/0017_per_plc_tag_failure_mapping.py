from django.db import migrations, models


def copy_legacy_station_mapping_to_tags(apps, schema_editor):
    """Seed each eligible tag from its station's legacy mapping.

    This is a one-time bootstrap. Operators can then adjust individual PLC tag
    mappings independently. Existing production events are deliberately not
    backfilled: their original per-tag configuration is not known.
    """
    Station = apps.get_model("core", "Station")
    PLCTag = apps.get_model("core", "PLCTag")
    for station in Station.objects.all().iterator():
        mapping = station.tag_state_mapping
        if not isinstance(mapping, dict) or not mapping:
            continue
        PLCTag.objects.filter(
            plc__station_id=station.pk,
            is_active=True,
            role="measurement",
            include_in_failure_analysis=True,
        ).update(state_mapping=mapping)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0016_automated_email_notifications"),
    ]

    operations = [
        migrations.AddField(
            model_name="plctag",
            name="state_mapping",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="productionevent",
            name="failure_tag_config_snapshot",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.RunPython(
            copy_legacy_station_mapping_to_tags,
            migrations.RunPython.noop,
        ),
    ]
