from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0017_per_plc_tag_failure_mapping"),
    ]

    operations = [
        migrations.CreateModel(
            name="LineCalibrationEmailLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("production_date", models.DateField()),
                ("recipient", models.EmailField(max_length=254)),
                ("calibration_per_piece", models.FloatField()),
                ("total_cycles", models.PositiveIntegerField()),
                ("passed_cycles", models.PositiveIntegerField()),
                ("threshold", models.FloatField(default=1.5)),
                ("delivery_status", models.CharField(choices=[("PENDING", "Pending"), ("SENT", "Sent"), ("FAILED", "Failed")], default="PENDING", max_length=12)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("error_message", models.TextField(blank=True)),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("next_retry_at", models.DateTimeField(default=timezone.now)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("production_line", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="calibration_email_logs", to="core.productionline")),
            ],
        ),
        migrations.AddConstraint(
            model_name="linecalibrationemaillog",
            constraint=models.UniqueConstraint(fields=("production_line", "production_date", "recipient"), name="unique_line_calibration_email_day"),
        ),
        migrations.AddIndex(
            model_name="linecalibrationemaillog",
            index=models.Index(fields=["delivery_status", "next_retry_at"], name="calib_email_retry_idx"),
        ),
    ]
