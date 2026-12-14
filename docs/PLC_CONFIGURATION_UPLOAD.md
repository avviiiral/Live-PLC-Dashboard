# PLC configuration upload

## Access and first-time setup

The configuration console requires a Django superuser. The Angular login uses Django session authentication and CSRF protection. The API independently enforces superuser permissions.

Plant, production-line, station, and station event-detection settings must exist before a PLC workbook can be imported. For an initial local deployment, create the private JSON configuration and run:

    cd backend
    python manage.py migrate
    python manage.py sync_plc_config --dry-run
    python manage.py sync_plc_config
    python manage.py createsuperuser

The JSON command is a bootstrap path. After bootstrap, the collector reads active configuration from the database, not from the JSON file.

## Workbook format

Download the template from the Configuration page. It contains a worksheet named PLC_Tags and these required columns:

| Column | Meaning |
|---|---|
| PLC_ID | Stable identifier within the station |
| PLC_Name | Display name |
| PLC_IP | IPv4 address |
| Protocol | siemens_s7 |
| Rack / Slot | Siemens connection settings |
| Tag_Name | Unique tag name on that PLC |
| Address | Siemens marker WORD address, e.g. MW3008 |
| Data_Type | int16 |
| Role | measurement, result or machine_state |
| Include_In_Failure_Analysis | Optional boolean; controls whether a measurement tag participates in failure-reason analysis |
| State_Mapping_JSON | Optional JSON object mapping raw tag values to semantic state/failure-reason labels for this PLC tag |

Use one row per tag. Repeat PLC metadata on every row for that PLC. Every PLC must contain exactly one result tag whose name matches the selected station's configured event_detection_config.trigger_tag. State mappings are independent per tag/PLC; enter a JSON object in `State_Mapping_JSON` when a measurement tag contributes state-based failure classification. For example: `{"0":"PASS","1":"Open Circuit","2":"Short Circuit"}`. Leave the cell empty when no mapping is configured. The preview validates JSON syntax and mapping shape before confirmation.

Only .xlsx files up to 5 MB and 5,000 data rows are accepted.

## Replace semantics

The preview endpoint validates the workbook without writing data. The confirm endpoint reparses the workbook and performs the replacement in one database transaction.

- PLCs in the workbook are created or updated and marked active.
- PLCs previously assigned to the station but omitted from the workbook are marked inactive.
- Existing active tags for imported PLCs are deactivated; new active tag versions are inserted.
- Tags belonging to omitted PLCs are deactivated.
- PLC and tag rows are not deleted.
- Production events are not deleted. The PLC foreign key uses PROTECT, retaining the PLC row preserves historical event relationships.
- The collector reloads from committed database configuration when the local runserver collector runtime is active.
- The station's physical production table (`production_station_..._s<id>`) is extended in the same transaction: new tags get new nullable columns, and columns of omitted tags are kept with their history.

## Ideal cycle time

The ideal cycle time is configured as a production-line default or a station-specific override in the Stations / PLC Configuration workflow. A station can inherit the line value or use its own custom value. It is the expected time for one unit on one PLC, from processing start to PASS/FAIL. Leave it unconfigured when it is not known; the dashboard reports that it is not configured instead of assuming a value. This value is also an input to the station's OEE Performance calculation.

A failed validation or database write does not apply a partial replacement.

## Machine state signal

To measure Machine Idle Time, give at most one tag per PLC the Role `machine_state`: the PLC's own running/busy signal, at whatever even `MW` address that PLC uses. Then, in the *Production analytics* panel, enter which raw values mean running and which mean stopped (for example `1` and `0`) and, optionally, after how many minutes of idling the dashboard should alert (empty uses the system default of 15 minutes). Any other value, a failed read or a disconnected PLC is recorded as unknown, never as idle. Leave both value fields empty to turn machine state off. Without the tag and the mapping, the dashboard shows "Machine state tag not configured". See the root README section *Machine idle time and utilization*.

## Dashboard analytics after configuration

Once the station configuration is saved and the collector records production events, the Overview page can aggregate those events at plant, production-line, or station scope. The Monthly production panel at the bottom of the page provides a month selector and daily Production, PASS, and FAIL totals for the selected scope. It is based on recorded production events; importing a PLC workbook does not create historical production counts.

## Local run

Use the same hostname for Angular and Django, either localhost or 127.0.0.1, so the browser session and CSRF cookies are shared across ports. The backend CORS defaults allow both common Angular development origins.

Start Django on port 8000 and Angular on port 4200. Sign in to Angular with the Django superuser, open PLC Configuration, select a station, download the template, fill it, preview it, and confirm.

Keep COLLECTION_ENABLED=false while testing the upload flow. After the database configuration is verified, use PLC_MODE=mock to verify collector reload without connecting to hardware. Physical Siemens communication requires an explicit PLC_MODE=siemens setting and network/hardware validation.

Browser station-status notifications are configured separately from PLC workbook import. For first-time setup, generate the Django and VAPID secrets with `python scripts/generate_secrets.py` from the repository root, then follow the root README section [Station status and browser push notifications](../README.md#station-status-and-browser-push-notifications). The notification dispatcher does not change PLC configuration or production-event collection.

The in-process collector runtime is integrated with the custom Django runserver command for local development. Multi-worker production deployments should run a dedicated collector process rather than starting one collector manager per web worker.


## Per-PLC failure analysis and historical snapshots

Each configured PLC tag may have its own raw-value-to-label mapping. Use the optional `State_Mapping_JSON` workbook column for the tag's mapping; do not assume that the same raw value means the same failure reason on different PLCs or stations. The `Include_In_Failure_Analysis` option determines whether an eligible measurement tag participates in failure analytics.

When the collector persists a production event, it snapshots the eligible active tag configuration and mapping into the event. Failure analytics classify that event from the stored snapshot, not from whatever configuration happens to be active today. This keeps new event classifications stable when a PLC workbook is re-imported later. Older events that predate the snapshot do not have a reliable per-tag mapping and are not automatically backfilled from current configuration; they can remain unclassified.

After updating an existing checkout to a branch containing these fields, run:

```powershell
cd backend
python manage.py migrate
python manage.py makemigrations --check --dry-run
```

The migration adds the per-tag mapping and event snapshot fields and seeds currently eligible tags from the legacy station mapping where a safe conversion is available. It does not invent event-time mappings for historical production records.


## OEE inputs and interpretation

The Overview calculates Overall Equipment Effectiveness per station when its required inputs are configured:

- **Availability** = (net scheduled time − event-gap-derived idle time) ÷ net scheduled time × 100. Net scheduled time is enabled shift time less enabled breaks and recorded maintenance.
- **Performance** = (station effective ideal cycle time × total PASS/FAIL cycles) ÷ operating time × 100.
- **Quality** = PASS cycles ÷ total PASS/FAIL cycles × 100.
- **OEE** = Availability × Performance × Quality ÷ 10,000.

OEE uses the station's effective ideal cycle time and effective schedule, including inherited line settings where applicable. Its idle-time input is inferred from production-event gaps per PLC; it is not the physical machine-state signal or the separate schedule-aware Station Status idle clock. Backend Performance is not capped at 100%. OEE is unavailable when a required input is missing, such as ideal cycle time, an enabled shift, net scheduled time or operating time. See the root [README — Overall Equipment Effectiveness](../README.md#overall-equipment-effectiveness-oee) for calculation details and limitations.
