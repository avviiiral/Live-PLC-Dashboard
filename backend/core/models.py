import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
import re
import unicodedata


def slug_id(value: str) -> str:
    """Generate a readable, stable identifier from an entity name."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Z0-9]+", "-", ascii_value.upper()).strip("-")
    if not slug:
        raise ValueError("Name must contain at least one letter or number.")
    return slug[:64].rstrip("-")


class Plant(models.Model):
    plant_id = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(models.functions.Lower("name"), name="unique_plant_name_ci")
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.plant_id:
            self.plant_id = slug_id(self.name)
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ProductionLine(models.Model):
    plant = models.ForeignKey(Plant, on_delete=models.PROTECT, related_name="lines")
    line_id = models.CharField(max_length=64)
    name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["plant", "line_id"], name="unique_line_per_plant"),
            models.UniqueConstraint("plant", models.functions.Lower("name"), name="unique_line_name_ci_per_plant"),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.line_id:
            self.line_id = slug_id(self.name)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.plant.name} / {self.name}"


class Station(models.Model):
    production_line = models.ForeignKey(ProductionLine, on_delete=models.PROTECT, related_name="stations")
    station_id = models.CharField(max_length=64)
    name = models.CharField(max_length=150)
    polling_interval_ms = models.PositiveIntegerField(default=1000)
    reconnect_interval_ms = models.PositiveIntegerField(default=3000)
    event_detection_config = models.JSONField(default=dict)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["production_line", "station_id"], name="unique_station_per_line"),
            models.UniqueConstraint("production_line", models.functions.Lower("name"), name="unique_station_name_ci_per_line"),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.station_id:
            self.station_id = slug_id(self.name)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.production_line.name} / {self.name}"


class PLCDevice(models.Model):
    class ConnectionStatus(models.TextChoices):
        UNKNOWN = "UNKNOWN", "Unknown"
        CONNECTED = "CONNECTED", "Connected"
        DISCONNECTED = "DISCONNECTED", "Disconnected"
        ERROR = "ERROR", "Error"

    class Protocol(models.TextChoices):
        SIEMENS_S7 = "siemens_s7", "Siemens S7"

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="plcs")
    plc_id = models.CharField(max_length=64)
    name = models.CharField(max_length=150)
    ip_address = models.GenericIPAddressField()
    protocol = models.CharField(max_length=32, choices=Protocol.choices, default=Protocol.SIEMENS_S7)
    rack = models.PositiveSmallIntegerField(default=0)
    slot = models.PositiveSmallIntegerField(default=1)
    connection_status = models.CharField(max_length=20, choices=ConnectionStatus.choices, default=ConnectionStatus.UNKNOWN)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["station", "plc_id"], name="unique_plc_per_station")
        ]

    def __str__(self):
        return f"{self.name} ({self.ip_address})"


class PLCTag(models.Model):
    class DataType(models.TextChoices):
        INT16 = "int16", "Signed 16-bit integer"

    class TagRole(models.TextChoices):
        MEASUREMENT = "measurement", "Measurement"
        RESULT = "result", "Production result"

    plc = models.ForeignKey(PLCDevice, on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(max_length=150)
    address = models.CharField(max_length=32)
    data_type = models.CharField(max_length=20, choices=DataType.choices, default=DataType.INT16)
    role = models.CharField(max_length=20, choices=TagRole.choices, default=TagRole.MEASUREMENT)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["plc", "name"], condition=Q(is_active=True), name="unique_active_tag_name_per_plc"),
            models.UniqueConstraint(fields=["plc", "address"], condition=Q(is_active=True), name="unique_active_tag_address_per_plc"),
        ]

    def __str__(self):
        return f"{self.plc.name} / {self.name} ({self.address})"


class ProductionEvent(models.Model):
    class Result(models.TextChoices):
        PASS = "PASS", "Pass"
        FAIL = "FAIL", "Fail"

    event_uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    plant = models.ForeignKey(Plant, on_delete=models.PROTECT, related_name="production_events")
    production_line = models.ForeignKey(ProductionLine, on_delete=models.PROTECT, related_name="production_events")
    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="production_events")
    plc = models.ForeignKey(PLCDevice, on_delete=models.PROTECT, related_name="production_events")
    result = models.CharField(max_length=10, choices=Result.choices)
    occurred_at = models.DateTimeField(default=timezone.now)
    received_at = models.DateTimeField(auto_now_add=True)
    tag_values = models.JSONField(default=dict)

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["plant", "occurred_at"], name="event_plant_time_idx"),
            models.Index(fields=["station", "occurred_at"], name="event_station_time_idx"),
            models.Index(fields=["plc", "occurred_at"], name="event_plc_time_idx"),
            models.Index(fields=["result", "occurred_at"], name="event_result_time_idx"),
        ]

    def __str__(self):
        return f"{self.station.name} / {self.result} / {self.occurred_at}"


class Role(models.Model):
    class Code(models.TextChoices):
        PLANT_HEAD = "PLANT_HEAD", "Plant Head"
        PRODUCTION_HEAD = "PRODUCTION_HEAD", "Production Head"
        LINE_HEAD = "LINE_HEAD", "Line Head"
        MAINTENANCE = "MAINTENANCE", "Maintenance"

    code = models.CharField(max_length=32, choices=Code.choices, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


class UserProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="user_profiles")
    assigned_lines = models.ManyToManyField(ProductionLine, blank=True, related_name="assigned_user_profiles")

    def __str__(self):
        return f"{self.user.username} / {self.role.name}"
