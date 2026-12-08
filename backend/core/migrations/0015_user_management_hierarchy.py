from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0014_station_maintenance_intervals"), ("auth", "0012_alter_user_first_name_max_length")]
    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="manager",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="managed_profiles", to="core.userprofile"),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="whatsapp_number",
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AlterField(
            model_name="role",
            name="code",
            field=models.CharField(choices=[("PLANT_HEAD", "Plant Head"), ("PRODUCTION_HEAD", "Production Head"), ("HOD_MANAGER", "HOD / Manager"), ("LINE_HEAD", "Line Head"), ("MAINTENANCE", "Maintenance")], max_length=32, unique=True),
        ),
        migrations.RunPython(
            lambda apps, schema_editor: apps.get_model("core", "Role").objects.get_or_create(code="HOD_MANAGER", defaults={"name": "HOD / Manager"}),
            migrations.RunPython.noop,
        ),
    ]
