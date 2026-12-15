import re
import unicodedata
import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

if TYPE_CHECKING:
    from datetime import datetime

    from django_stubs_ext.db.models.manager import RelatedManager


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

    if TYPE_CHECKING:
        lines: RelatedManager["ProductionLine"]

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="unique_plant_name_ci")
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
    # Default ideal cycle time for stations that inherit it. NULL means not configured.
    default_ideal_cycle_time_seconds = models.DecimalField(
        max_digits=9, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        plant_id: int
        stations: RelatedManager["Station"]
        shifts: RelatedManager["ProductionShift"]

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["plant", "line_id"], name="unique_line_per_plant"),
            models.UniqueConstraint("plant", Lower("name"), name="unique_line_name_ci_per_plant"),
            models.CheckConstraint(
                condition=Q(default_ideal_cycle_time_seconds__isnull=True)
                | Q(default_ideal_cycle_time_seconds__gt=0),
                name="line_default_ideal_cycle_time_positive",
            ),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.line_id:
            self.line_id = slug_id(self.name)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.plant.name} / {self.name}"


class ConfigurationMode(models.TextChoices):
    INHERIT = "INHERIT", "Inherit from production line"
    CUSTOM = "CUSTOM", "Custom station configuration"


class Station(models.Model):
    production_line = models.ForeignKey(ProductionLine, on_delete=models.PROTECT, related_name="stations")
    station_id = models.CharField(max_length=64)
    name = models.CharField(max_length=150)
    polling_interval_ms = models.PositiveIntegerField(default=1000)
    reconnect_interval_ms = models.PositiveIntegerField(default=3000)
    event_detection_config = models.JSONField(default=dict)
    # Raw PLC state values mapped to labels per station; keys are JSON strings.
    tag_state_mapping = models.JSONField(default=dict, blank=True)
    # {"running_values": [...], "stopped_values": [...], "idle_alert_threshold_seconds": n|null}
    # for the PLCs' machine_state tags. Empty means machine state is not configured.
    machine_state_config = models.JSONField(default=dict, blank=True)
    # INHERIT uses the line default; CUSTOM uses ideal_cycle_time_seconds below.
    cycle_time_mode = models.CharField(
        max_length=10, choices=ConfigurationMode.choices, default=ConfigurationMode.INHERIT,
    )
    # Station override, set only in CUSTOM mode; never defaulted.
    ideal_cycle_time_seconds = models.DecimalField(
        max_digits=9, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    # INHERIT uses the line's shifts and breaks; CUSTOM uses this station's own.
    schedule_mode = models.CharField(
        max_length=10, choices=ConfigurationMode.choices, default=ConfigurationMode.INHERIT,
    )
    # Alert when no PASS or FAIL production result is recorded
    # within this station-specific time threshold.
    # NULL means inactivity monitoring is not configured.
    no_result_alert_threshold_seconds = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    # Temporary planned maintenance window. Inactivity monitoring is paused
    # for this station until maintenance_until; timestamps are retained so the
    # idle clock can resume without counting the maintenance interval.
    maintenance_started_at = models.DateTimeField(null=True, blank=True)
    maintenance_until = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        production_line_id: int
        plcs: RelatedManager["PLCDevice"]
        production_events: RelatedManager["ProductionEvent"]
        data_table: "StationDataTable"
        # Present only on stations loaded by the querysets that add them:
        active_plc_count: int  # analytics: .annotate(active_plc_count=Count("plcs", ...))
        last_result_at: datetime | None  # monitored_stations(): latest PASS/FAIL subquery

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["production_line", "station_id"], name="unique_station_per_line"),
            models.UniqueConstraint("production_line", Lower("name"), name="unique_station_name_ci_per_line"),
            models.CheckConstraint(
                condition=Q(ideal_cycle_time_seconds__isnull=True) | Q(ideal_cycle_time_seconds__gt=0),
                name="station_ideal_cycle_time_positive",
            ),
            models.CheckConstraint(
                condition=Q(cycle_time_mode=ConfigurationMode.INHERIT, ideal_cycle_time_seconds__isnull=True)
                | Q(cycle_time_mode=ConfigurationMode.CUSTOM, ideal_cycle_time_seconds__isnull=False),
                name="station_cycle_time_override_matches_mode",
            ),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.station_id:
            self.station_id = slug_id(self.name)
        return super().save(*args, **kwargs)

    @property
    def effective_ideal_cycle_time_seconds(self):
        """Ideal cycle time the station uses: its override or the line default (may be None)."""
        if self.cycle_time_mode == ConfigurationMode.CUSTOM:
            return self.ideal_cycle_time_seconds
        return self.production_line.default_ideal_cycle_time_seconds

    def __str__(self):
        return f"{self.production_line.name} / {self.name}"


class ProductionShift(models.Model):
    """One shift of a line default schedule or of a station custom schedule.

    Exactly one owner is set. Times are plant-local wall-clock times; an end at
    or before the start continues into the next day (end == start is 24 hours).
    working_days is a bit mask of ISO weekdays (bit 0 = Monday) of the day the
    shift starts.
    """

    production_line = models.ForeignKey(
        ProductionLine, on_delete=models.CASCADE, null=True, blank=True, related_name="shifts",
    )
    station = models.ForeignKey(Station, on_delete=models.CASCADE, null=True, blank=True, related_name="shifts")
    name = models.CharField(max_length=100)
    start_time = models.TimeField()
    end_time = models.TimeField()
    working_days = models.PositiveSmallIntegerField()
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_time", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(production_line__isnull=False, station__isnull=True)
                | Q(production_line__isnull=True, station__isnull=False),
                name="shift_has_exactly_one_owner",
            ),
            models.CheckConstraint(
                condition=Q(working_days__gte=1, working_days__lte=127), name="shift_working_days_valid",
            ),
        ]

    def __str__(self):
        return f"{self.name} {self.start_time:%H:%M}-{self.end_time:%H:%M}"


class ShiftBreak(models.Model):
    """A pause inside its parent shift; plant-local wall-clock times."""

    shift = models.ForeignKey(ProductionShift, on_delete=models.CASCADE, related_name="breaks")
    name = models.CharField(max_length=100)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_time", "id"]
        constraints = [
            models.CheckConstraint(condition=~Q(start_time=models.F("end_time")), name="break_not_empty"),
        ]

    def __str__(self):
        return f"{self.name} {self.start_time:%H:%M}-{self.end_time:%H:%M}"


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

    if TYPE_CHECKING:
        tags: RelatedManager["PLCTag"]
        # Present only on PLCs loaded with Prefetch("tags", to_attr="active_tags") (analytics.station_live).
        active_tags: list["PLCTag"]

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
        MACHINE_STATE = "machine_state", "Machine running state"

    plc = models.ForeignKey(PLCDevice, on_delete=models.CASCADE, related_name="tags")
    name = models.CharField(max_length=150)
    address = models.CharField(max_length=32)
    data_type = models.CharField(max_length=20, choices=DataType.choices, default=DataType.INT16)
    role = models.CharField(max_length=20, choices=TagRole.choices, default=TagRole.MEASUREMENT)
    include_in_failure_analysis = models.BooleanField(default=True)
    # Per-PLC-tag mapping of raw values to semantic labels. Empty means unmapped.
    state_mapping = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        plc_id: int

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
    # Immutable PLC tag configuration used to classify this event.
    failure_tag_config_snapshot = models.JSONField(default=dict, blank=True)
    # Observed processing start and measured duration (monotonic clock).
    # NULL when the cycle was not fully observed or the measurement is invalid.
    cycle_start_at = models.DateTimeField(null=True, blank=True)
    cycle_time_seconds = models.FloatField(null=True, blank=True)
    # Hour bucket in PRODUCTION_REPORTING_TIMEZONE: [hour_bucket_start, hour_bucket_end).
    production_date = models.DateField(null=True, blank=True)
    hour_bucket_start = models.DateTimeField(null=True, blank=True)
    hour_bucket_end = models.DateTimeField(null=True, blank=True)

    if TYPE_CHECKING:
        station_id: int
        plc_id: int

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["plant", "occurred_at"], name="event_plant_time_idx"),
            models.Index(fields=["station", "occurred_at"], name="event_station_time_idx"),
            models.Index(fields=["plc", "occurred_at"], name="event_plc_time_idx"),
            models.Index(fields=["result", "occurred_at"], name="event_result_time_idx"),
            models.Index(fields=["production_line", "occurred_at"], name="event_line_time_idx"),
            models.Index(fields=["occurred_at"], name="event_time_idx"),
            models.Index(fields=["hour_bucket_start"], name="event_hour_bucket_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(cycle_time_seconds__isnull=True) | Q(cycle_time_seconds__gte=0),
                name="event_cycle_time_non_negative",
            ),
        ]

    def assign_hour_bucket(self):
        from core.services.time_buckets import hour_bucket_for

        bucket = hour_bucket_for(self.occurred_at)
        self.production_date = bucket.production_date
        self.hour_bucket_start = bucket.start
        self.hour_bucket_end = bucket.end

    def save(self, *args, **kwargs):
        if self.occurred_at and (self.hour_bucket_start is None or self.production_date is None):
            self.assign_hour_bucket()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {
                    "production_date", "hour_bucket_start", "hour_bucket_end",
                }
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.station.name} / {self.result} / {self.occurred_at}"


class MachineStateInterval(models.Model):
    """One continuous machine state of one PLC, counted as [started_at, last_observed_at).

    Each row is a state transition (previous_state -> state). The open row
    (ended_at NULL) is extended by collector heartbeats; time after
    last_observed_at was not observed and is reported as unknown, never as
    running or idle.
    """

    class State(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        IDLE = "IDLE", "Idle"
        UNKNOWN = "UNKNOWN", "Unknown"

    station = models.ForeignKey(Station, on_delete=models.PROTECT, related_name="machine_state_intervals")
    plc = models.ForeignKey(PLCDevice, on_delete=models.PROTECT, related_name="machine_state_intervals")
    state = models.CharField(max_length=10, choices=State.choices)
    # Blank when the state before/after this row was not observed (first sample, collector gap, still open).
    previous_state = models.CharField(max_length=10, choices=State.choices, blank=True)
    next_state = models.CharField(max_length=10, choices=State.choices, blank=True)
    started_at = models.DateTimeField()
    last_observed_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    source_tag = models.CharField(max_length=150)
    raw_value = models.IntegerField(null=True, blank=True)
    connection_status = models.CharField(max_length=20, choices=PLCDevice.ConnectionStatus.choices)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        station_id: int

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["station", "last_observed_at"], name="machine_state_station_idx"),
            models.Index(fields=["plc", "last_observed_at"], name="machine_state_plc_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["plc"], condition=Q(ended_at__isnull=True), name="one_open_machine_state_per_plc",
            ),
            models.CheckConstraint(
                condition=Q(last_observed_at__gte=models.F("started_at")),
                name="machine_state_observed_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.plc} / {self.state} from {self.started_at}"


class StationMaintenanceInterval(models.Model):
    """One maintenance episode with its manually entered start time."""

    station = models.ForeignKey(
        Station, on_delete=models.CASCADE, related_name="maintenance_intervals",
    )
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        indexes = [
            models.Index(fields=["station", "started_at"], name="maintenance_station_start_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["station"], condition=Q(ended_at__isnull=True),
                name="one_open_maintenance",
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gt=models.F("started_at")),
                name="maintenance_end_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.station} maintenance from {self.started_at}"


class StationDataTable(models.Model):
    """Registry of the physical per-station production table.

    The table name is fixed when the table is first created and is never
    renamed or dropped, even if the station is renamed or deactivated.
    """

    station = models.OneToOneField(Station, on_delete=models.PROTECT, related_name="data_table")
    table_name = models.CharField(max_length=63, unique=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        columns: RelatedManager["StationDataColumn"]

    class Meta:
        ordering = ["table_name"]

    def __str__(self):
        return self.table_name


class StationDataColumn(models.Model):
    """Mapping of one configured PLC tag to a typed column of a station table.

    Columns are never dropped. When a tag is removed from the active
    configuration the column is marked inactive and its history is retained.
    """

    data_table = models.ForeignKey(StationDataTable, on_delete=models.PROTECT, related_name="columns")
    plc = models.ForeignKey(PLCDevice, on_delete=models.PROTECT, related_name="data_columns")
    tag_name = models.CharField(max_length=150)
    data_type = models.CharField(max_length=20)
    column_name = models.CharField(max_length=63)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        plc_id: int

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["data_table", "column_name"], name="unique_station_data_column_name"),
            models.UniqueConstraint(
                fields=["data_table", "plc", "tag_name", "data_type"],
                name="unique_station_data_column_tag",
            ),
        ]

    def __str__(self):
        return f"{self.data_table.table_name}.{self.column_name}"


class PLCLiveSnapshot(models.Model):
    """Latest reading for one PLC. Updated in place on every collector poll."""

    plc = models.OneToOneField(PLCDevice, on_delete=models.CASCADE, related_name="live_snapshot")
    connection_status = models.CharField(
        max_length=20, choices=PLCDevice.ConnectionStatus.choices,
        default=PLCDevice.ConnectionStatus.UNKNOWN,
    )
    tag_values = models.JSONField(default=dict)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["plc_id"]

    def __str__(self):
        return f"{self.plc} / {self.connection_status}"


class Role(models.Model):
    class Code(models.TextChoices):
        PLANT_HEAD = "PLANT_HEAD", "Plant Head"
        PRODUCTION_HEAD = "PRODUCTION_HEAD", "Production Head"
        HOD_MANAGER = "HOD_MANAGER", "HOD / Manager"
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
    manager = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="managed_profiles")
    whatsapp_number = models.CharField(max_length=20, blank=True)

    if TYPE_CHECKING:
        objects: models.Manager["UserProfile"]
        user_id: int
        manager_id: int | None
        managed_profiles: RelatedManager["UserProfile"]

    def __str__(self):
        return f"{self.user.username} / {self.role.name}"


class WebPushSubscription(models.Model):
    """A browser Push API endpoint registered by an authenticated user."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="web_push_subscriptions")
    endpoint = models.URLField(max_length=2048, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    expiration_time = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"Web push subscription for {self.user}"


class StationStatusNotification(models.Model):
    """Notification dispatch checkpoint for one station idle episode.

    notification_number is the last idle-ladder step sent (step 1 at the idle
    threshold, then one per 120 eligible seconds); next_due_at is the
    recalculated due time of the following step, NULL when none is scheduled.
    """
    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="status_notifications")
    last_result_at = models.DateTimeField()
    notification_number = models.PositiveIntegerField(default=0)
    next_due_at = models.DateTimeField(null=True, blank=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    if TYPE_CHECKING:
        station_id: int

    class Meta:
        constraints = [models.UniqueConstraint(fields=["station", "last_result_at"], name="unique_station_idle_episode")]
        indexes = [models.Index(fields=["next_due_at"], name="station_status_due_idx")]

    def __str__(self):
        return f"{self.station} idle since {self.last_result_at}"


# Email notification models are separated to keep core.models focused on
# operational entities while registering them with the existing core app.
from core.notification_models import (  # noqa: E402,F401
    PLCConnectionEmailLog, PLCConnectionEpisode,
    StationIdleEmailLog, StationIdleEpisode, LineCalibrationEmailLog,
)
