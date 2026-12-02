from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.RemoveConstraint(model_name="plctag", name="unique_tag_name_per_plc"),
        migrations.RemoveConstraint(model_name="plctag", name="unique_tag_address_per_plc"),
        migrations.AddConstraint(
            model_name="plctag",
            constraint=models.UniqueConstraint(
                fields=("plc", "name"),
                condition=Q(is_active=True),
                name="unique_active_tag_name_per_plc",
            ),
        ),
        migrations.AddConstraint(
            model_name="plctag",
            constraint=models.UniqueConstraint(
                fields=("plc", "address"),
                condition=Q(is_active=True),
                name="unique_active_tag_address_per_plc",
            ),
        ),
    ]
