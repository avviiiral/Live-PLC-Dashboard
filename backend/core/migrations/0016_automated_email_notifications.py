from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0015_user_management_hierarchy"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.CreateModel(
            name="StationIdleEpisode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("idle_started_at", models.DateTimeField()),
                ("maintenance_started_at", models.DateTimeField(blank=True, null=True)),
                ("recovered_at", models.DateTimeField(blank=True, null=True)),
                ("status", models.CharField(choices=[("ACTIVE", "Active"), ("MAINTENANCE", "Maintenance"), ("RECOVERED", "Recovered")], default="ACTIVE", max_length=16)),
                ("last_escalation_level", models.PositiveSmallIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("station", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="idle_email_episodes", to="core.station")),
            ],
            options={"ordering": ["-idle_started_at"]},
        ),
        migrations.AddConstraint(
            model_name="stationidleepisode",
            constraint=models.UniqueConstraint(fields=("station",), condition=models.Q(status="ACTIVE"), name="one_active_station_idle_email"),
        ),
        migrations.AddIndex(
            model_name="stationidleepisode",
            index=models.Index(fields=["status", "idle_started_at"], name="idle_email_status_start_idx"),
        ),
        migrations.CreateModel(
            name="StationIdleEmailLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("escalation_level", models.PositiveSmallIntegerField()),
                ("recipient", models.EmailField(max_length=254)),
                ("delivery_status", models.CharField(choices=[("PENDING", "Pending"), ("SENT", "Sent"), ("FAILED", "Failed")], default="PENDING", max_length=12)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("error_message", models.TextField(blank=True)),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("next_retry_at", models.DateTimeField(default=timezone.now)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("episode", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="email_logs", to="core.stationidleepisode")),
            ],
        ),
        migrations.AddConstraint(
            model_name="stationidleemaillog",
            constraint=models.UniqueConstraint(fields=("episode", "escalation_level", "recipient"), name="unique_idle_email_recipient_level"),
        ),
        migrations.AddIndex(
            model_name="stationidleemaillog",
            index=models.Index(fields=["delivery_status", "next_retry_at"], name="idle_email_retry_idx"),
        ),
        migrations.CreateModel(
            name="PLCConnectionEpisode",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("disconnected_at", models.DateTimeField()),
                ("last_connected_at", models.DateTimeField(blank=True, null=True)),
                ("eligible_disconnect_seconds", models.PositiveIntegerField(default=0)),
                ("eligible_checkpoint_at", models.DateTimeField(blank=True, null=True)),
                ("alert_threshold_seconds", models.PositiveIntegerField(default=1800)),
                ("alert_sent_at", models.DateTimeField(blank=True, null=True)),
                ("recovered_at", models.DateTimeField(blank=True, null=True)),
                ("status", models.CharField(choices=[("DISCONNECTED", "Disconnected"), ("ALERT_SENT", "Alert sent"), ("RECOVERED", "Recovered")], default="DISCONNECTED", max_length=16)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("plc_device", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="connection_email_episodes", to="core.plcdevice")),
            ],
        ),
        migrations.AddConstraint(
            model_name="plcconnectionepisode",
            constraint=models.UniqueConstraint(fields=("plc_device",), condition=models.Q(status__in=["DISCONNECTED", "ALERT_SENT"]), name="one_open_plc_connection_email"),
        ),
        migrations.AddIndex(
            model_name="plcconnectionepisode",
            index=models.Index(fields=["status", "eligible_checkpoint_at"], name="plc_email_status_checkpoint_idx"),
        ),
        migrations.CreateModel(
            name="PLCConnectionEmailLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("recipient", models.EmailField(max_length=254)),
                ("delivery_status", models.CharField(choices=[("PENDING", "Pending"), ("SENT", "Sent"), ("FAILED", "Failed")], default="PENDING", max_length=12)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("error_message", models.TextField(blank=True)),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("next_retry_at", models.DateTimeField(default=timezone.now)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("connection_episode", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="email_logs", to="core.plcconnectionepisode")),
            ],
        ),
        migrations.AddConstraint(
            model_name="plcconnectionemaillog",
            constraint=models.UniqueConstraint(fields=("connection_episode", "recipient"), name="unique_plc_email_recipient"),
        ),
        migrations.AddIndex(
            model_name="plcconnectionemaillog",
            index=models.Index(fields=["delivery_status", "next_retry_at"], name="plc_email_retry_idx"),
        ),
    ]
