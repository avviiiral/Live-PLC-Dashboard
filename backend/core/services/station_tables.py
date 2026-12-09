"""Physical per-station production tables.

Every station gets one dedicated table, for example::

    production_station_bgliin_20_amp_manual_middle_testing_s1

The name is derived from the stable plant/line/station identifiers plus the
station primary key (``_s<pk>``), so two stations whose sanitized names happen
to collide still receive different tables. The name is recorded in
``StationDataTable`` when the table is created and never changes afterwards,
even if the station is renamed.

Each table has a fixed set of common columns and one nullable, typed column
per configured PLC tag, named ``<plc_id>__<tag_name>`` (sanitized). Tag
columns are recorded in ``StationDataColumn``. Columns and tables are never
dropped: replacing a PLC configuration only marks registry rows inactive, so
historical values remain queryable.

All DDL goes through Django's schema editor, which quotes identifiers for the
active backend. Identifiers are additionally sanitized and validated against
``IDENTIFIER_PATTERN`` before use. SQLite and PostgreSQL are supported; both
roll back DDL with the surrounding transaction, so table/column creation and
the registry rows are committed (or discarded) together.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import unicodedata
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from django.apps.registry import Apps
from django.db import DatabaseError, connection, models, transaction
from django.utils import timezone

from core.models import PLCTag, ProductionEvent, Station, StationDataColumn, StationDataTable
from core.services.time_buckets import hour_bucket_for

logger = logging.getLogger(__name__)

TABLE_PREFIX = "production_station_"
# PostgreSQL truncates identifiers longer than 63 bytes (NAMEDATALEN - 1).
MAX_IDENTIFIER_LENGTH = 63
IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
SUPPORTED_VENDORS = {"sqlite", "postgresql"}

COMMON_COLUMNS = (
    "id", "event_uuid", "occurred_at", "production_date", "hour_bucket_start",
    "hour_bucket_end", "plc_id", "production_result", "cycle_start_at",
    "cycle_time_seconds", "received_at", "tag_values_json",
)
INDEXED_COMMON_COLUMNS = ("occurred_at", "hour_bucket_start", "production_result")

# Configured tag data type -> Django field class for the typed column.
# Extend this mapping together with the PLC adapters when new types are supported.
TAG_FIELD_TYPES: dict[str, type[models.Field]] = {
    "int16": models.SmallIntegerField,
}
INT16_RANGE = (-32768, 32767)


class StationTableError(Exception):
    """Raised when a station table cannot be created or synchronized safely."""


def sanitize_identifier_part(value: Any) -> str:
    """Lowercase ASCII, with runs of other characters collapsed to one underscore."""
    normalized = unicodedata.normalize("NFKD", str(value))
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "_", ascii_value).strip("_")


def validate_identifier(name: str) -> str:
    if not IDENTIFIER_PATTERN.fullmatch(name or ""):
        raise StationTableError(f"Unsafe database identifier: {name!r}")
    return name


def _digest(*parts: Any, length: int = 8) -> str:
    raw = "\x1f".join(str(part) for part in parts).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:length]


def build_station_table_name(plant_id: str, line_id: str, station_id: str, station_pk: int | None) -> str:
    """Readable, deterministic table name with a collision-proof ``_s<pk>`` suffix."""
    if not isinstance(station_pk, int) or station_pk <= 0:
        raise StationTableError("A saved station primary key is required to name its table.")
    suffix = f"_s{station_pk}"
    readable = "_".join(sanitize_identifier_part(part) or "x" for part in (plant_id, line_id, station_id))
    budget = MAX_IDENTIFIER_LENGTH - len(TABLE_PREFIX) - len(suffix)
    readable = readable[:budget].rstrip("_") or "x"
    return validate_identifier(f"{TABLE_PREFIX}{readable}{suffix}")


def build_tag_column_name(plc_code: str, tag_name: str, taken: Iterable[str] = ()) -> str:
    """Column name ``<plc>__<tag>``; truncated with a hash and de-duplicated when needed."""
    taken = set(taken) | set(COMMON_COLUMNS)
    base = f"{sanitize_identifier_part(plc_code) or 'plc'}__{sanitize_identifier_part(tag_name) or 'tag'}"
    if not base[0].isalpha():
        base = f"c_{base}"

    def fit(stem: str, extra: str = "") -> str:
        if len(stem) + len(extra) <= MAX_IDENTIFIER_LENGTH:
            return stem + extra
        hashed = f"_{_digest(plc_code, tag_name)}"
        return stem[: MAX_IDENTIFIER_LENGTH - len(hashed) - len(extra)].rstrip("_") + hashed + extra

    candidate = fit(base)
    counter = 2
    while candidate in taken:
        candidate = fit(base, f"_{counter}")
        counter += 1
    return validate_identifier(candidate)


@dataclass(frozen=True)
class TagColumn:
    plc_code: str
    tag_name: str
    data_type: str
    column_name: str
    attname: str
    is_active: bool


@dataclass
class StationTableSchema:
    station_pk: int
    table_name: str
    model: type[models.Model]
    columns: list[TagColumn] = field(default_factory=list)

    @property
    def column_map(self) -> dict[tuple[str, str], TagColumn]:
        mapping: dict[tuple[str, str], TagColumn] = {}
        for column in self.columns:
            key = (column.plc_code, column.tag_name)
            # Prefer the active column if a tag was ever re-typed.
            if key not in mapping or (column.is_active and not mapping[key].is_active):
                mapping[key] = column
        return mapping


def build_station_row_model(table_name: str, columns: Iterable[TagColumn]) -> type[models.Model]:
    """Build an unmanaged model class for one station table in an isolated app registry."""
    validate_identifier(table_name)
    # managed=True so the schema editor emits the db_index indexes; the model
    # lives in a private Apps registry and is never seen by migrations.
    meta = type("Meta", (), {
        "app_label": "station_data", "db_table": table_name,
        "apps": Apps(), "managed": True,
    })
    attrs: dict[str, Any] = {
        "__module__": __name__,
        "Meta": meta,
        "id": models.BigAutoField(primary_key=True),
        "event_uuid": models.UUIDField(unique=True),
        "occurred_at": models.DateTimeField(db_index=True),
        "production_date": models.DateField(),
        "hour_bucket_start": models.DateTimeField(db_index=True),
        "hour_bucket_end": models.DateTimeField(),
        "plc_id": models.CharField(max_length=64),
        "production_result": models.CharField(max_length=10, db_index=True),
        "cycle_start_at": models.DateTimeField(null=True),
        "cycle_time_seconds": models.FloatField(null=True),
        "received_at": models.DateTimeField(),
        "tag_values_json": models.JSONField(default=dict),
    }
    for column in columns:
        field_class = TAG_FIELD_TYPES.get(column.data_type)
        if field_class is None:
            raise StationTableError(f"Unsupported tag data type {column.data_type!r} for {column.column_name}.")
        attrs[column.attname] = field_class(null=True, db_column=validate_identifier(column.column_name))
    return type(f"StationRow_{_digest(table_name, length=12)}", (models.Model,), attrs)


@contextmanager
def _additive_schema_editor(connection):
    """Schema editor for additive DDL only.

    Django's SQLite editor refuses to open inside ``atomic()`` because table
    *rebuilds* must disable foreign-key checks. Station tables have no foreign
    keys and are only ever changed with CREATE TABLE, ALTER TABLE ADD COLUMN
    (nullable, no default) and CREATE INDEX, none of which rebuild the table.
    Callers must not use this editor for any other operation.
    """
    if connection.vendor not in SUPPORTED_VENDORS:
        raise StationTableError(f"Station tables support SQLite and PostgreSQL, not {connection.vendor}.")
    editor = connection.schema_editor(atomic=False)
    editor.deferred_sql = []
    yield editor
    for sql in editor.deferred_sql:
        editor.execute(sql, None)


_locks_guard = threading.Lock()
_station_locks: dict[int, threading.RLock] = defaultdict(threading.RLock)
# station pk -> (table name, physical columns verified to exist). Populated on commit only.
_verified_physical_columns: dict[int, tuple[str, frozenset[str]]] = {}


def _station_lock(station_pk: int) -> threading.RLock:
    with _locks_guard:
        return _station_locks[station_pk]


def clear_schema_cache() -> None:
    _verified_physical_columns.clear()


def _registry_columns(data_table: StationDataTable) -> list[TagColumn]:
    return [
        TagColumn(
            plc_code=column.plc.plc_id, tag_name=column.tag_name, data_type=column.data_type,
            column_name=column.column_name, attname=f"tag_{column.pk}", is_active=column.is_active,
        )
        for column in data_table.columns.select_related("plc").order_by("id")
    ]


def _sync_registry(station: Station, data_table: StationDataTable) -> bool:
    """Align registry columns with the station's active configured tags. Returns True if changed."""
    active_tags = (
        PLCTag.objects.filter(plc__station=station, plc__is_active=True, is_active=True)
        .select_related("plc").order_by("plc__plc_id", "id")
    )
    existing = {
        (column.plc_id, column.tag_name, column.data_type): column
        for column in data_table.columns.all()
    }
    taken = {column.column_name for column in existing.values()}
    active_keys = set()
    changed = False
    for tag in active_tags:
        if tag.data_type not in TAG_FIELD_TYPES:
            raise StationTableError(f"Tag {tag.name!r} uses unsupported data type {tag.data_type!r}.")
        key = (tag.plc_id, tag.name, tag.data_type)
        if key in active_keys:
            continue
        active_keys.add(key)
        column = existing.get(key)
        if column is None:
            name = build_tag_column_name(tag.plc.plc_id, tag.name, taken)
            taken.add(name)
            existing[key] = StationDataColumn.objects.create(
                data_table=data_table, plc=tag.plc, tag_name=tag.name,
                data_type=tag.data_type, column_name=name, is_active=True,
            )
            changed = True
        elif not column.is_active:
            column.is_active = True
            column.save(update_fields=["is_active", "updated_at"])
            changed = True
    for key, column in existing.items():
        if key not in active_keys and column.is_active:
            column.is_active = False
            column.save(update_fields=["is_active", "updated_at"])
            changed = True
    return changed


def _index_exists(constraints: dict, column: str, unique: bool = False) -> bool:
    for details in constraints.values():
        if details.get("columns") == [column] and (details.get("index") or details.get("unique")):
            if not unique or details.get("unique"):
                return True
    return False


def _sync_physical_table(connection, schema: StationTableSchema) -> None:
    model = schema.model
    table = schema.table_name
    with connection.cursor() as cursor:
        exists = table in connection.introspection.table_names(cursor)
        described = (
            {column.name for column in connection.introspection.get_table_description(cursor, table)}
            if exists else set()
        )
        constraints = connection.introspection.get_constraints(cursor, table) if exists else {}

    with _additive_schema_editor(connection) as editor:
        if not exists:
            editor.create_model(model)
            logger.info("Created station production table %s", table)
            return
        missing_common = [name for name in COMMON_COLUMNS if name not in described]
        if missing_common:
            raise StationTableError(
                f"Existing table {table} is missing required columns {missing_common}; "
                "refusing to modify a table with an unexpected structure."
            )
        for model_field in model._meta.local_fields:
            if model_field.column in described:
                continue
            if not model_field.null or model_field.has_default() or model_field.unique:
                raise StationTableError(f"Refusing non-additive change for {table}.{model_field.column}.")
            editor.add_field(model, model_field)
            logger.info("Added column %s to station table %s", model_field.column, table)
        quote = connection.ops.quote_name
        if not _index_exists(constraints, "event_uuid", unique=True):
            name = validate_identifier(f"st_{_digest(table, 'event_uuid')}_uniq")
            editor.execute(f"CREATE UNIQUE INDEX {quote(name)} ON {quote(table)} ({quote('event_uuid')})")
        for column in INDEXED_COMMON_COLUMNS:
            if not _index_exists(constraints, column):
                name = validate_identifier(f"st_{_digest(table, column)}_idx")
                editor.add_index(model, models.Index(fields=[column], name=name))


def _sync_locked(station: Station) -> StationTableSchema:
    station = (
        Station.objects.select_for_update()
        .select_related("production_line__plant").get(pk=station.pk)
    )
    data_table = StationDataTable.objects.filter(station=station).first()
    if data_table is None:
        line = station.production_line
        data_table = StationDataTable.objects.create(
            station=station,
            table_name=build_station_table_name(line.plant.plant_id, line.line_id, station.station_id, station.pk),
        )
    validate_identifier(data_table.table_name)
    _sync_registry(station, data_table)
    columns = _registry_columns(data_table)
    schema = StationTableSchema(
        station_pk=station.pk, table_name=data_table.table_name,
        model=build_station_row_model(data_table.table_name, columns), columns=columns,
    )
    wanted = frozenset(COMMON_COLUMNS) | {column.column_name for column in columns}
    cached = _verified_physical_columns.get(station.pk)
    if cached is None or cached[0] != schema.table_name or not wanted <= cached[1]:
        _sync_physical_table(connection, schema)
        StationDataTable.objects.filter(pk=data_table.pk).update(last_synced_at=timezone.now())
        station_pk, verified = station.pk, (schema.table_name, wanted)
        transaction.on_commit(lambda: _verified_physical_columns.__setitem__(station_pk, verified))
    return schema


def ensure_station_table(station: Station) -> StationTableSchema:
    """Create or extend ``station``'s physical table and registry. Safe to call repeatedly.

    Never drops tables or columns. Runs in its own transaction (a savepoint if
    the caller already has one) so DDL and registry rows are kept consistent.
    """
    if station.pk is None:
        raise StationTableError("Save the station before creating its table.")
    with _station_lock(station.pk):
        for attempt in (1, 2):
            try:
                with transaction.atomic():
                    return _sync_locked(station)
            except DatabaseError:
                # A concurrent process may have created the same table/column
                # between introspection and DDL; re-introspect once.
                _verified_physical_columns.pop(station.pk, None)
                if attempt == 2:
                    raise
                logger.warning("Retrying station table sync for station pk=%s", station.pk, exc_info=True)
    raise StationTableError("unreachable")  # pragma: no cover


def _coerce_tag_value(value: Any, data_type: str) -> int | None:
    if data_type == "int16":
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value if INT16_RANGE[0] <= value <= INT16_RANGE[1] else None
    return None


def build_station_row(
    schema: StationTableSchema, *, event_uuid, occurred_at: datetime, plc_code: str, result: str,
    tag_values: dict[str, Any], cycle_start_at: datetime | None = None,
    cycle_time_seconds: float | None = None, received_at: datetime | None = None,
) -> models.Model:
    bucket = hour_bucket_for(occurred_at)
    values: dict[str, Any] = {
        "event_uuid": event_uuid, "occurred_at": occurred_at,
        "production_date": bucket.production_date, "hour_bucket_start": bucket.start,
        "hour_bucket_end": bucket.end, "plc_id": plc_code, "production_result": result,
        "cycle_start_at": cycle_start_at, "cycle_time_seconds": cycle_time_seconds,
        "received_at": received_at or timezone.now(), "tag_values_json": dict(tag_values or {}),
    }
    column_map = schema.column_map
    for tag_name, value in (tag_values or {}).items():
        column = column_map.get((plc_code, tag_name))
        if column is not None:
            values[column.attname] = _coerce_tag_value(value, column.data_type)
    return schema.model(**values)


def insert_station_rows(schema: StationTableSchema, rows: list[models.Model]) -> None:
    """Insert rows, silently skipping any event_uuid that is already stored."""
    if rows:
        schema.model._base_manager.bulk_create(rows, ignore_conflicts=True)


def station_row_from_event(schema: StationTableSchema, event: ProductionEvent) -> models.Model:
    return build_station_row(
        schema, event_uuid=event.event_uuid, occurred_at=event.occurred_at,
        plc_code=event.plc.plc_id, result=event.result, tag_values=event.tag_values,
        cycle_start_at=event.cycle_start_at, cycle_time_seconds=event.cycle_time_seconds,
        received_at=event.received_at,
    )


def backfill_station_table(station: Station, batch_size: int = 500) -> int:
    """Copy ledger events of ``station`` into its physical table (idempotent). Returns events scanned."""
    schema = ensure_station_table(station)
    scanned = 0
    batch: list[models.Model] = []
    events = ProductionEvent.objects.filter(station=station).select_related("plc").order_by("id")
    for event in events.iterator(chunk_size=batch_size):
        batch.append(station_row_from_event(schema, event))
        scanned += 1
        if len(batch) >= batch_size:
            with transaction.atomic():
                insert_station_rows(schema, batch)
            batch = []
    if batch:
        with transaction.atomic():
            insert_station_rows(schema, batch)
    return scanned
