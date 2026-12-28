# PLC configuration upload and event-time tag mapping

This guide describes the PLC workbook import workflow, validation, replacement behavior, production-event persistence, failure analysis, cycle-time configuration and the related analytics inputs.

## Access and first-time setup

The PLC Configuration console is restricted to Django Super Users. The Angular login uses Django session authentication and CSRF protection; the backend independently enforces the same privileged access.

Create or select the plant, production line and station before importing a workbook. For initial local setup, run from the repository root:

```powershell
python scripts/generate_secrets.py
cd backend
python manage.py migrate
python manage.py sync_station_tables
python manage.py createsuperuser
python manage.py check
```

An optional private `config/plc_config.json` file can bootstrap the plant/line/station hierarchy and PLC configuration:

```powershell
python manage.py sync_plc_config --dry-run
python manage.py sync_plc_config
```

The dry run validates the input and executes the database synchronization inside a rolled-back transaction. After bootstrap, runtime collection reads active configuration from the database, not from the JSON file. Keep the JSON file private and do not commit it.

## Workbook format

Download the current workbook template from **Configuration → PLC Configuration**. The workbook must:

- be an `.xlsx` file;
- be 5 MB or smaller;
- contain a worksheet named `PLC_Tags`;
- contain no more than 5,000 data rows; and
- have unique column headers.

Header matching is case-insensitive. These columns are mandatory:

| Column | Meaning |
|---|---|
| `PLC_ID` | Stable identifier for this PLC within the selected station |
| `PLC_Name` | PLC display name |
| `PLC_IP` | IPv4 address of the PLC |
| `Protocol` | Currently `siemens_s7` |
| `Rack` | Siemens rack setting |
| `Slot` | Siemens slot setting |
| `Tag_Name` | Tag name configured for the PLC |
| `Address` | Siemens marker WORD address, such as `MW3008` |
| `Data_Type` | Currently `int16` |
| `Role` | `measurement`, `result`, or `machine_state` |

Use one row per tag. Repeat the PLC metadata (`PLC_ID`, name, IP, protocol, rack and slot) on every tag row for that PLC.

Optional columns:

| Column | Meaning |
|---|---|
| `Include_In_Failure_Analysis` | Boolean. When false, the measurement tag is ignored by failure-reason analytics. |
| `State_Mapping_JSON` | JSON object mapping raw INT16 values for this tag to semantic labels. |

Example mapping:

```json
{"0":"PASS","1":"Open Circuit","2":"FAIL"}
```

This example does not define the values for a specific PLC. Use the values and labels that match the PLC program and test semantics.

## Workbook validation

The backend validates the workbook before it can be confirmed:

- the file extension, file size, worksheet and required headers;
- duplicate header names;
- valid IPv4 addresses and supported protocol/data type;
- Siemens marker WORD address syntax and even MW byte offsets;
- non-negative integer rack/slot values;
- duplicate tag names or addresses within a PLC;
- valid role values and optional boolean inclusion values;
- valid JSON object shape in `State_Mapping_JSON`;
- exactly one `result` tag per PLC;
- the result tag name must match the selected station's configured `event_detection.trigger_tag`;
- a PLC may have at most one `machine_state` tag.

A station must have its event-detection trigger tag configured before workbook import. The import endpoint does not invent a result tag or assume a particular PLC memory address.

## Preview and replacement semantics

The Preview action validates the workbook but does not write PLC/tag configuration.

Confirm reparses the workbook and applies its replacement in a database transaction:

- PLCs represented in the workbook are created or updated and marked active.
- Previously configured PLCs for the station that are omitted from the workbook are marked inactive.
- Existing active tags for imported PLCs are deactivated; new active tag versions are inserted.
- Tags belonging to omitted PLCs are deactivated.
- PLC and tag records are retained for historical relationships; they are not deleted.
- The station's physical production table is created or extended as necessary in the same configuration workflow.
- Newly imported tag definitions receive typed nullable columns in that station's table.
- Columns from omitted tags are retained so historical values remain queryable.
- A failed validation or database write does not apply a partial replacement.

After a successful import, the database is the active collector configuration. The collector reloads the active station/PLC/tag configuration when the runtime detects a configuration change.

## Event-detection configuration

Event detection is configured per station and applied independently to each PLC's configured trigger tag. The configuration includes:

- `trigger_tag`: exact tag name that carries the production result state;
- `active_values`: raw values accepted as final results;
- `rearm_value`: idle value that must be observed before the next event;
- `result_mapping`: maps each active raw value to `PASS` or `FAIL`;
- optional `processing_value`: intermediate processing state, default `3`;
- optional `result_polling_interval_ms`: default 200 ms, minimum 50 ms;
- optional cycle-time maximum poll-gap factor, taken from the backend setting.

The detector requires an observed re-arm/idle value before it accepts a result. The normal sequence is idle → processing → PASS/FAIL → idle. The processing state is optional for result counting: idle → PASS/FAIL is still recorded, but cycle time is `NULL` because a processing start was not observed. A result value present at collector startup is not counted until the detector first observes the re-arm value. Each PLC detector is independent of the other PLC detectors at the same station.

The normal event detector does not require a fixed tag name or hardcoded PLC IP. The station's `trigger_tag` and PLC workbook provide those values. Note that the separate `monitor_cycle_signals` troubleshooting command contains a diagnostic-only optional lookup for an MW438 start-time signal (or tag names `start_time`/`start_time_mw438`); this does not drive normal production event detection or failure classification.

## Per-PLC failure-state mappings

### What is stored with each event

When a PLC produces a new PASS/FAIL event, `collector/services/event_persistence.py` snapshots the emitting PLC's active result and measurement tag configuration into `ProductionEvent.failure_tag_config_snapshot`.

The event-time snapshot contains:

- tag names and roles;
- each measurement tag's `include_in_failure_analysis` setting;
- per-tag `state_mapping`;
- the station-level `event_detection_config.measurement_result_mapping` when configured; and
- a mapping for the result tag, using its per-tag mapping when populated or the station's configured `event_detection_config.result_mapping` otherwise.

The snapshot is written when the event is first inserted. Re-importing a workbook later does not overwrite a production event's configuration snapshot.

### Exact classification logic

The current `core/services/analytics.py` classifier applies these rules to each failed event:

1. The event must be a stored `FAIL` production event.
2. Its snapshot must contain exactly one tag with role `result`.
3. The raw value for that result tag must exist in `tag_values` and map to the semantic label `FAIL` (case-insensitive).
4. Only snapshot measurement tags with `include_in_failure_analysis=true` are eligible.
5. For each eligible measurement, its raw value must exist in the event's tag values.
6. When a station-level measurement mapping is present in the snapshot, that mapping is used; otherwise the tag's own `state_mapping` is used.
7. A measurement contributes a test-failure reason only when the applicable mapping resolves the raw value to the label `FAIL` (case-insensitive).

The master result mapping and each test measurement mapping serve different purposes. A master result of FAIL gates the reason analysis, but it does not automatically mark every measurement as failed. A measurement raw value such as `2` contributes only when its applicable mapping maps that value to `FAIL`. A master raw value such as `2` also has no special meaning unless the result tag mapping maps it to `FAIL`.

No tag name or raw failure value is hardcoded into this logic. The values are resolved from each event's snapshot.

### Failure analytics behavior

- The failure-reason distribution counts failed test occurrences, not unique failed products.
- One failed product can contribute more than one reason when multiple included measurement tags map to `FAIL`.
- The percentage denominator is the total number of classified failed test occurrences.
- Backend summary metadata reports failed events, classified/unclassified failed events, multi-reason events and reason counts.
- Hourly failure data contains classified reason occurrences and an unclassified count in the API payload. The Angular hourly failure chart displays classified reasons only; it does not render an Unclassified reason series.

### Historical-data limitation

Events created before `failure_tag_config_snapshot` was captured do not have an event-time snapshot and cannot be safely classified from today's PLC configuration. Events with older snapshot shapes may have only per-tag mapping data. Existing snapshots are not migrated using today's mapping and are not silently reclassified after workbook replacement. Such historical events can remain unclassified.

Use the read-only diagnostic from `backend`:

```powershell
python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING --limit 100
```

`--station-id` expects the station's configured identifier, not its database primary key. Review:

- the raw result value stored in the event;
- the snapshot result-role tag and its state mapping;
- the measurement tags captured in that same snapshot;
- each measurement's include flag;
- station-level measurement mapping metadata or each tag's own mapping; and
- whether the PLC actually reported the test values during the event.

Do not backfill old event snapshots with current tag mappings unless there is an explicit, independently validated historical mapping source.

## Dashboard hierarchy and OEE scope

The Overview supports four dedicated scopes:

- **All plants:** a plant-comparison view listing configured plants, including plants with no recorded production, with drill-down into a selected plant.
- **Plant:** compares the selected plant's production lines and allows selecting a line.
- **Line:** compares stations in the selected line and allows selecting a station.
- **Station:** shows detailed production analytics, PLC output and station-level chart popups.

Comparison totals are aggregated from station production records. PASS, FAIL and measured cycle-time samples are aggregated across the stations belonging to each plant or line. Configured entities with no events remain visible with zero output and unavailable ratio/cycle-time values rather than disappearing.

The station chart launcher contains the OEE parameter breakdown as a modal item. Historical date selection hides live Station Status; it does not rewrite historical events or change OEE calculations.

## Ideal cycle time and station schedules

Ideal cycle time is configured per line as a default or per station as an override. A station selects `INHERIT` or `CUSTOM` for cycle time independently from its shift schedule mode.

- Inherited cycle time reads the current line default.
- Custom cycle time reads the station's `ideal_cycle_time_seconds`.
- Blank/unset ideal cycle time remains unavailable; no value is assumed.
- The station ideal is the expected processing time for one unit on one PLC and is used by OEE Performance and theoretical capacity.

Station Status also has a separate station-specific `idle_timeout_minutes`. It is not the ideal cycle time and it is not inherited from the line. Blank disables no-result inactivity monitoring for that station.

The line can define enabled shifts and breaks. A station can inherit that schedule or select a custom station schedule. Times use `PRODUCTION_REPORTING_TIMEZONE`; an end time at or before the start time continues into the next local day. The station no-result idle clock accumulates only in enabled shift time outside enabled breaks and maintenance.

## Physical machine-state signal

To collect physical machine running/idle time:

1. Assign the relevant PLC tag the `machine_state` role in the workbook.
2. Configure the station's running and stopped raw-value lists in **Stations / Production analytics** or the station configuration API.
3. Optionally set a per-station machine-state idle alert threshold.

A PLC may have at most one `machine_state` tag. The collector reads it through that PLC's existing adapter and classifies it using the station's configured value lists. Missing tags/mapping, failed reads, disconnected PLCs and unrecognized values are represented as unknown. There is no default machine-state tag or raw value.

## Overall Equipment Effectiveness

OEE uses the station's effective ideal cycle time and shift schedule:

- Availability = operating seconds ÷ net scheduled seconds × 100.
- Performance = ideal cycle time × PASS/FAIL cycles ÷ operating seconds × 100.
- Quality = PASS cycles ÷ total PASS/FAIL cycles × 100.
- OEE = Availability × Performance × Quality ÷ 10,000.

Net scheduled time is enabled shift time less enabled breaks and maintenance. Estimated idle time is derived from station-level gaps between production results beyond the 60-second result-gap grace; operating time is net scheduled time less estimated idle time. Estimated idle is capped at net scheduled time for the availability calculation. It is not a physical machine-state interval and is not Station Status's configured no-result timeout. Performance is not capped by the backend.

For line and plant results, the API combines additive station inputs and recalculates the ratios. Missing required inputs can make OEE unavailable; the dashboard does not silently average percentages from only configured stations.

## Local verification

From the repository root:

```powershell
# Backend
cd backend
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test core.tests.test_plc_excel
python manage.py test core.tests.test_failure_analysis
python manage.py test collector.tests.test_event_persistence

# Optional database synchronization
python manage.py sync_station_tables
```

For a safe collector check, keep `COLLECTION_ENABLED=false` while editing configuration, then set `PLC_MODE=mock` and `COLLECTION_ENABLED=true` after the database configuration is verified. The mock adapter does not simulate a complete physical production cycle; use automated tests to validate detector transitions.

Never commit `.env`, private JSON configuration, real PLC IPs, rack/slot details that are confidential, passwords or SMTP credentials.
