"""Durable SMTP notification episodes and per-recipient delivery attempts."""
from django.db import models
from django.db.models import Q
from django.utils import timezone


class StationIdleEpisode(models.Model):
    class State(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        MAINTENANCE = "MAINTENANCE", "Maintenance"
        RECOVERED = "RECOVERED", "Recovered"

    station = models.ForeignKey("core.Station", on_delete=models.CASCADE, related_name="idle_email_episodes")
    idle_started_at = models.DateTimeField()
    maintenance_started_at = models.DateTimeField(null=True, blank=True)
    recovered_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=State.choices, default=State.ACTIVE)
    last_escalation_level = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-idle_started_at"]
        constraints = [
            models.UniqueConstraint(fields=["station"], condition=Q(status="ACTIVE"), name="one_active_station_idle_email"),
        ]
        indexes = [models.Index(fields=["status", "idle_started_at"], name="idle_email_status_start_idx")]


class StationIdleEmailLog(models.Model):
    class Delivery(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    episode = models.ForeignKey(StationIdleEpisode, on_delete=models.CASCADE, related_name="email_logs")
    escalation_level = models.PositiveSmallIntegerField()
    recipient = models.EmailField()
    delivery_status = models.CharField(max_length=12, choices=Delivery.choices, default=Delivery.PENDING)
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_retry_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["episode", "escalation_level", "recipient"], name="unique_idle_email_rcpt_level"),
        ]
        indexes = [models.Index(fields=["delivery_status", "next_retry_at"], name="idle_email_retry_idx")]


class PLCConnectionEpisode(models.Model):
    class State(models.TextChoices):
        DISCONNECTED = "DISCONNECTED", "Disconnected"
        ALERT_SENT = "ALERT_SENT", "Alert sent"
        RECOVERED = "RECOVERED", "Recovered"

    plc_device = models.ForeignKey("core.PLCDevice", on_delete=models.CASCADE, related_name="connection_email_episodes")
    disconnected_at = models.DateTimeField()
    last_connected_at = models.DateTimeField(null=True, blank=True)
    eligible_disconnect_seconds = models.PositiveIntegerField(default=0)
    eligible_checkpoint_at = models.DateTimeField(null=True, blank=True)
    alert_threshold_seconds = models.PositiveIntegerField(default=1800)
    alert_sent_at = models.DateTimeField(null=True, blank=True)
    recovered_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=State.choices, default=State.DISCONNECTED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plc_device"], condition=Q(status__in=["DISCONNECTED", "ALERT_SENT"]), name="one_open_plc_connection_email"),
        ]
        indexes = [models.Index(fields=["status", "eligible_checkpoint_at"], name="plc_email_status_ckpt_idx")]


class PLCConnectionEmailLog(models.Model):
    class Delivery(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    connection_episode = models.ForeignKey(PLCConnectionEpisode, on_delete=models.CASCADE, related_name="email_logs")
    recipient = models.EmailField()
    delivery_status = models.CharField(max_length=12, choices=Delivery.choices, default=Delivery.PENDING)
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_retry_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["connection_episode", "recipient"], name="unique_plc_email_recipient")]
        indexes = [models.Index(fields=["delivery_status", "next_retry_at"], name="plc_email_retry_idx")]


class LineCalibrationEmailLog(models.Model):
    """One threshold alert per line, production date and assigned line-head recipient."""

    class Delivery(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"

    production_line = models.ForeignKey(
        "core.ProductionLine", on_delete=models.CASCADE, related_name="calibration_email_logs",
    )
    production_date = models.DateField()
    recipient = models.EmailField()
    calibration_per_piece = models.FloatField()
    total_cycles = models.PositiveIntegerField()
    passed_cycles = models.PositiveIntegerField()
    threshold = models.FloatField(default=1.5)
    delivery_status = models.CharField(
        max_length=12, choices=Delivery.choices, default=Delivery.PENDING,
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_retry_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["production_line", "production_date", "recipient"],
                name="unique_line_calibration_email_day",
            ),
        ]
        indexes = [
            models.Index(fields=["delivery_status", "next_retry_at"], name="calib_email_retry_idx"),
        ]
