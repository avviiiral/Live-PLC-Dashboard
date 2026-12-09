from django.db import migrations, models
from django.db.models.functions import Lower


class Migration(migrations.Migration):
    dependencies = [("core", "0002_active_plc_tag_constraints")]

    operations = [
        migrations.AddConstraint(model_name="plant", constraint=models.UniqueConstraint(Lower("name"), name="unique_plant_name_ci")),
        migrations.AddConstraint(model_name="productionline", constraint=models.UniqueConstraint("plant", Lower("name"), name="unique_line_name_ci_per_plant")),
        migrations.AddConstraint(model_name="station", constraint=models.UniqueConstraint("production_line", Lower("name"), name="unique_station_name_ci_per_line")),
    ]
