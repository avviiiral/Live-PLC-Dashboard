# Live PLC Dashboard — IIoT 4.0

A configurable Industrial IoT platform for monitoring PLC-connected production stations, collecting machine data, and recording PASS/FAIL production events.

The repository currently contains a Django REST backend, an Angular dashboard, and a database-backed PLC collector runtime. The application is designed for local/on-premises operation: the database can remain on the factory or development machine, and PLC connection details are kept in private local configuration rather than committed to Git.

> **Implementation status:** The current branch includes plant/line/station hierarchy, session authentication and scoped role-based user management; station-level OEE (Availability, Performance and Quality) using configured cycle times and production schedules; Siemens S7 and mock PLC adapters; Excel-based PLC/tag configuration; per-station production tables; live PLC snapshots; PASS/FAIL event persistence; hourly/monthly analytics; cycle-time and machine-state utilization; shift/break scheduling and maintenance intervals; schedule-aware Station Status and browser push notifications; automated station-idle and PLC-disconnection email monitoring with a delivery-history API; and per-PLC-tag failure-state mappings captured in each new production event. The app stores WhatsApp contact numbers but does not send WhatsApp messages. Automated tests use mock PLCs and fake Snap7 clients; they do not prove communication with physical PLCs. Physical PLC operation and production deployment still require site-specific network, hardware, security, and load validation.

## Contents

- [Architecture](#architecture)
- [Technology stack](#technology-stack)
- [Repository layout](#repository-layout)
- [Prerequisites](#prerequisites)
- [Quick start — Windows PowerShell](#quick-start--windows-powershell)
- [Environment configuration](#environment-configuration)
- [Private PLC JSON bootstrap](#private-plc-json-bootstrap)
- [PLC configuration through Excel](#plc-configuration-through-excel)
- [Collector operation and safety](#collector-operation-and-safety)
- [Database and data model](#database-and-data-model)
- [Station production tables](#station-production-tables)
- [Live PLC snapshots](#live-plc-snapshots)
- [Hourly production data](#hourly-production-data)
- [Monthly production](#monthly-production)
- [Cycle time](#cycle-time)
- [Overall Equipment Effectiveness (OEE)](#overall-equipment-effectiveness-oee)
- [Machine idle time and utilization](#machine-idle-time-and-utilization)
- [Production dashboard](#production-dashboard)
- [Station status and browser push notifications](#station-status-and-browser-push-notifications)
- [Automated email notifications](#automated-email-notifications)
- [Per-PLC failure-state mappings](#per-plc-failure-state-mappings)
- [Analytics API](#analytics-api)
- [Upgrading an existing installation](#upgrading-an-existing-installation)
- [Authentication and access](#authentication-and-access)
- [Tests and build checks](#tests-and-build-checks)
- [Commands reference](commands.md)
- [Troubleshooting](#troubleshooting)
- [Security notes](#security-notes)

## Architecture

```mermaid
flowchart LR
    PLC[Siemens S7 PLCs]
    Collector[Collector runtime<br/>one thread per station]
    Snap[(PLC live snapshots<br/>1 row per PLC)]
    Ledger[(ProductionEvent ledger)]
    Tables[(production_station_* tables<br/>1 table per station)]
    API[Django + DRF<br/>analytics endpoints]
    UI[Angular dashboard<br/>4 s polling]

    PLC -->|Read-only polling| Collector
    Collector -->|Every poll: upsert| Snap
    Collector -->|Each completed cycle,<br/>one transaction| Ledger
    Collector -->|same event_uuid| Tables
    API --> Snap
    API --> Ledger
    UI <-->|REST / session + CSRF| API
```

- **Frontend:** Angular application served independently during development.
- **Backend:** Django and Django REST Framework provide authentication, configuration APIs, persistence, and application services.
- **Collector:** Collector threads are managed by the custom Django `runserver` command when collection is enabled. The collector loads active PLC and tag configuration from the database.
- **Database:** SQLite is the default local database. PostgreSQL is supported through Django's database configuration.
- **Configuration:** `config/plc_config.json` is a private bootstrap input. After bootstrap, the database is the runtime source of truth for collector configuration.
- **Data flow:** every poll updates one live snapshot row per PLC. Every completed idle → processing → PASS/FAIL cycle is stored once in the central `ProductionEvent` ledger and once in the station's own physical table, in the same transaction, keyed by the same `event_uuid`. Polling samples are never stored as production units. The dashboard aggregates the ledger on the backend.

The current collector adapters include `mock` and `siemens_s7`. Modbus TCP is not currently implemented as an active adapter.

## Technology stack

| Area | Technology |
|---|---|
| Frontend | Angular 22, TypeScript, RxJS |
| Backend | Python 3.11+, Django 5.2, Django REST Framework |
| Database | SQLite or PostgreSQL |
| PLC communication | python-snap7 / Siemens S7, mock PLC |
| Excel configuration | openpyxl |
| Authentication | Django session authentication and CSRF protection |
| API | REST under `/api/v1/` |

## Repository layout

```text
Live-PLC-Dashboard/
├── backend/
│   ├── collector/
│   │   ├── adapters/          # Mock and Siemens S7 adapters
│   │   ├── management/commands/ # monitor_cycle_signals
│   │   ├── services/          # Polling, event detection + cycle timing, persistence,
│   │   │                      # live snapshots, runtime
│   │   └── tests/
│   ├── core/
│   │   ├── api/               # Authentication, configuration and dashboard endpoints
│   │   ├── management/commands/ # runserver, sync, diagnostics and push dispatcher commands
│   │   ├── migrations/
│   │   ├── services/          # PLC config, Excel import, station tables, time buckets,
│   │   │                      # production analytics
│   │   └── tests/
│   ├── project_config/        # Django settings, ASGI, URL configuration
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── src/app/
│   │   ├── pages/             # Login, overview/charts, configuration, stations and user management
│   │   └── services/          # Auth, configuration and dashboard API clients
│   ├── src/testing/           # Shared test fixtures
│   ├── package.json
│   └── angular.json
├── config/
│   └── plc_config.json        # Create locally; intentionally git-ignored
├── docs/
│   └── PLC_CONFIGURATION_UPLOAD.md
├── commands.md
├── .env.example
├── .gitignore
└── README.md
```

## Prerequisites

- Windows 10/11 or a compatible development environment.
- Python 3.11 or newer.
- Node.js and npm compatible with the Angular CLI version in `frontend/package.json`.
- Git.
- For physical Siemens S7 tests: reachable PLC network, correct CPU/rack/slot settings, and authorized read access.
- PostgreSQL only if you choose PostgreSQL instead of the default SQLite database.

## Quick start — Windows PowerShell

### 1. Clone the repository

```powershell
git clone https://github.com/avviiiral/Live-PLC-Dashboard.git
cd Live-PLC-Dashboard
git switch main
```

If you already have the repository cloned, update this feature branch:

```powershell
git fetch origin
git switch feature/automated-email-notifications
git pull --ff-only origin main
```

### 2. Create the root environment file

Run from the repository root:

```powershell
Copy-Item .env.example .env
```

Generate the Django secret and Web Push VAPID key pair in one step:

```powershell
python scripts/generate_secrets.py
```

Run this command from the repository root. It updates `DJANGO_SECRET_KEY`, `WEB_PUSH_VAPID_PUBLIC_KEY` and `WEB_PUSH_VAPID_PRIVATE_KEY` in the root `.env`, and writes the VAPID private PEM to `backend/vapid_private.pem`. Both secret files are git-ignored. Run the generator once for a new installation and retain the generated keys. Regenerating VAPID keys invalidates existing browser subscriptions. Do not commit `.env` or the private PEM.

For a safe first run, set:

```dotenv
DJANGO_DEBUG=true
DB_ENGINE=sqlite
SQLITE_PATH=backend/db.sqlite3
COLLECTION_ENABLED=false
PLC_MODE=mock
```

The example environment file already includes the local Angular CORS and CSRF origins. Dotenv assignments must use `KEY=value` syntax; do not use YAML-style colons or quoted Python list syntax.

### 3. Set up and migrate the backend

Open a PowerShell terminal at the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r backend\requirements.txt

cd backend
python manage.py migrate
python manage.py sync_station_tables
python manage.py createsuperuser
python manage.py check
```

`sync_station_tables` creates the per-station production tables for stations that already exist. New stations get their table automatically; running the command again is harmless.

If PowerShell blocks virtual-environment activation, use the appropriate execution policy for your machine or invoke the environment's Python directly at `.venv\Scripts\python.exe`.

### 4. Start the backend

From the `backend` directory:

```powershell
python manage.py runserver 127.0.0.1:8000
```

The custom Django `runserver` command manages the in-process collector runtime. With `COLLECTION_ENABLED=false`, Django runs without collector threads. Keep this setting false during initial setup and Excel configuration testing.

### 5. Install and start the frontend

Open a second PowerShell terminal:

```powershell
cd path\to\Live-PLC-Dashboard\frontend
npm install
npm start
```

Open [http://localhost:4200](http://localhost:4200).

If port 4200 is already occupied, Angular may offer another port. Use the actual URL printed by Angular. If you use a different frontend origin, add that exact origin to both `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` in the root `.env`, then restart Django.

### 6. Sign in

Use the Django superuser created with `python manage.py createsuperuser`. The configuration console's API also enforces superuser permissions.

## Environment configuration

The backend loads the root-level `.env` file. The committed `.env.example` documents the supported variables.

| Variable | Purpose | Default/example |
|---|---|---|
| `DJANGO_SECRET_KEY` | Django signing secret; required | Set a unique secret |
| `DJANGO_DEBUG` | Django debug mode | `true` in development |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated allowed hosts | `localhost,127.0.0.1` |
| `DB_ENGINE` | Database backend | `sqlite` |
| `SQLITE_PATH` | SQLite file path, relative to repo root unless absolute | `backend/db.sqlite3` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection settings | Local PostgreSQL values |
| `COLLECTION_ENABLED` | Start collector threads with custom runserver | `false` when omitted; the committed example sets `true`, so set it to `false` during initial setup |
| `PLC_MODE` | Adapter mode: `mock` or `siemens` | `mock` |
| `PRODUCTION_REPORTING_TIMEZONE` | IANA timezone for production dates and hour buckets | `Asia/Kolkata` |
| `LIVE_SNAPSHOT_STALE_SECONDS` | Minimum age (seconds) after which a PLC reading counts as stale; the effective threshold is the larger of this and 3 × the station polling interval | `15` |
| `DASHBOARD_MAX_RANGE_DAYS` | Longest date range accepted by the analytics endpoints | `31` |
| `CYCLE_TIME_MAX_POLL_GAP_FACTOR` | A cycle time is discarded (stored as NULL) if two reads during the cycle are further apart than this multiple of the polling interval | `5` |
| `MACHINE_IDLE_ALERT_THRESHOLD_SECONDS` | Default idle-alert threshold; a station's machine-state mapping may override it | `900` |
| `WEB_PUSH_VAPID_PUBLIC_KEY` | VAPID public key exposed to authenticated browsers for Push API subscription | Generated by `python scripts/generate_secrets.py` |
| `WEB_PUSH_VAPID_PRIVATE_KEY` | Path to the generated VAPID private PEM used by the backend to sign push messages | Absolute path written by generator |
| `WEB_PUSH_VAPID_CLAIMS_EMAIL` | Contact identity included in VAPID claims | `mailto:admin@example.com` |
| `SQLITE_WAL` | Optional: enable SQLite WAL journal mode so dashboard reads do not wait for collector writes | `false` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins | Local port 4200 |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated trusted frontend origins | Local port 4200 |

`API_HOST` and `API_PORT` are present in the example configuration for local setup, but the documented Django development command explicitly binds to `127.0.0.1:8000`.

For PostgreSQL, set `DB_ENGINE=postgresql` and provide the database credentials. Ensure the database exists and is reachable before running migrations.

## Private PLC JSON bootstrap

The optional initial configuration file is:

```text
config/plc_config.json
```

This file is intentionally excluded from Git. It can contain plant hierarchy, PLC IP addresses, and memory tag definitions. Do not commit actual PLC addresses or credentials.

The JSON schema is validated by `backend/core/services/plc_config.py`. At a high level, it contains:

- `schema_version`
- `plants[]`, each with `plant_id`, `plant_name`, and `lines[]`
- Lines with `line_id`, `line_name`, and `stations[]`
- Stations with IDs/names, polling and reconnect intervals, `event_detection`, and `plcs[]`
- PLCs with `plc_id`, `name`, `ip_address`, `protocol`, `rack`, `slot`, and `tags[]`
- Tags with `name`, `address`, `data_type`, and `role`

Supported configuration values currently include Siemens S7 (`siemens_s7`), signed 16-bit integer tags (`int16`), and `measurement`, `result`, or `machine_state` tag roles. Each PLC must include the station's configured trigger tag.

After creating the private JSON file, run the bootstrap command from `backend`:

```powershell
python manage.py sync_plc_config --dry-run
python manage.py sync_plc_config
```

The dry run validates and executes the synchronization inside a transaction that is rolled back. The normal command writes the hierarchy and PLC configuration to the database. Runtime collection reads from the database, not from the JSON file.

Plant, line, and station IDs created through the configuration API are generated from their names. Existing IDs are not automatically rewritten when names change.

## PLC configuration through Excel

A Django superuser can manage the hierarchy and import PLC/tag configuration from the Angular Configuration page.

1. Create or select a Plant, Production Line, and Station.
2. Download the PLC configuration workbook template.
3. Populate the `PLC_Tags` worksheet.
4. Upload the `.xlsx` workbook and run Preview.
5. Review validation results, then Confirm to replace the station's active PLC/tag configuration.

Required `PLC_Tags` columns:

| Column | Description |
|---|---|
| `PLC_ID` | Stable PLC identifier within the station |
| `PLC_Name` | PLC display name |
| `PLC_IP` | PLC IPv4 address |
| `Protocol` | Currently `siemens_s7` |
| `Rack` / `Slot` | Siemens connection settings |
| `Tag_Name` | Tag name |
| `Address` | Siemens marker WORD address, e.g. `MW3008` |
| `Data_Type` | Currently `int16` |
| `Role` | `measurement`, `result`, or `machine_state` |

Use one row per tag and repeat the PLC metadata on every row for that PLC. Each PLC must have exactly one result tag, and its name must match the selected station's `event_detection_config.trigger_tag`.

Import constraints:
- Only `.xlsx` workbooks are accepted.
- Maximum workbook size: 5 MB.
- Maximum data rows: 5,000.
- PLC IP addresses must be valid IPv4 addresses.
- Siemens MW byte offsets must be even.
- Duplicate tag names or addresses on the same PLC are rejected.

**Replacement behavior:** PLCs included in the workbook are created or updated and activated. Omitted PLCs are deactivated. Existing active tag versions are deactivated and new versions are inserted. Historical PLC/tag rows and production events are retained; production events are not deleted by configuration replacement. Preview does not write configuration changes. Confirmation applies the replacement transactionally.

See [docs/PLC_CONFIGURATION_UPLOAD.md](docs/PLC_CONFIGURATION_UPLOAD.md) for additional details.

## Collector operation and safety

The collector runtime is controlled by two environment variables:

| Setting | Behavior |
|---|---|
| `COLLECTION_ENABLED=false` | Do not start collector threads; recommended during setup and configuration |
| `COLLECTION_ENABLED=true` | Start database-configured station collectors when the custom Django `runserver` command starts |
| `PLC_MODE=mock` | Use the mock PLC adapter |
| `PLC_MODE=siemens` | Use the Siemens S7 adapter |

Important operational notes:

- The collector uses active PLC and tag configuration stored in the database.
- The collector is intended to read PLC memory; it does not need to write process values.
- Keep collection disabled until the station, PLC addresses, tags, event trigger, and network access have been reviewed.
- Test the complete workflow with `PLC_MODE=mock` before connecting to physical equipment.
- Set `PLC_MODE=siemens` only after confirming the target PLC, rack/slot, network route, and authorized read access.
- The in-process collector runtime is tied to the custom Django development `runserver` command. Do not run multiple web workers that each start an in-process collector. A production deployment should use a dedicated collector process and a production-grade Django ASGI/WSGI server.

The event detector supports station-configured trigger values, re-arm behavior, and processing state. Configure and validate the event sequence against the actual PLC program before relying on production counts.

## Database and data model

Django-managed tables:

| Model | Purpose |
|---|---|
| `Plant`, `ProductionLine`, `Station` | Hierarchy. `Station.ideal_cycle_time_seconds` (nullable, > 0) is configured per station. |
| `PLCDevice`, `PLCTag` | Active and historical PLC/tag configuration (rows are deactivated, never deleted). |
| `ProductionEvent` | Central ledger of every completed cycle across all plants: result, `occurred_at`, `cycle_start_at`, `cycle_time_seconds`, `production_date`, `hour_bucket_start`, `hour_bucket_end`, tag values (JSON). Indexed on `occurred_at`, `hour_bucket_start`, (plant/line/station/plc/result, `occurred_at`); `event_uuid` is unique. |
| `StationDataTable` | Registry: station → physical table name (never changes once created). |
| `StationDataColumn` | Registry: (PLC, tag, data type) → physical column, with `is_active`. |
| `PLCLiveSnapshot` | One row per PLC with the latest values and connection state. |
| `Role`, `UserProfile` | Role hierarchy, manager relationship, stored WhatsApp contact number and assigned plant/line scope anchors used by server-side authorization. This branch does not send WhatsApp messages. |
| `StationIdleEpisode`, `StationIdleEmailLog` | Persistent station-idle email episodes and per-level/per-recipient delivery, retry and status history. |
| `PLCConnectionEpisode`, `PLCConnectionEmailLog` | Persistent per-PLC disconnection episodes and Super User email delivery/retry history. |

Physical, service-managed tables: one `production_station_*` table per station (next section).

SQLite is suitable for local development. PostgreSQL is available for deployments requiring a server database. Both are covered by the automated tests. Database backups and retention policies must be established for production use.

## Station production tables

Every station has its own physical table holding one row per completed production cycle at that station.

**Naming.** `production_station_<plant_id>_<line_id>_<station_id>_s<station pk>`, built from the stable hierarchy identifiers, lower-cased, with every run of characters other than `a-z0-9` replaced by `_`, and cut to PostgreSQL's 63-character identifier limit. The `_s<pk>` suffix keeps names unique even when two sanitized names collide. Example: plant BGLIIN, line 20 Amp Manual, station Middle Testing (database id 1) → `production_station_bgliin_20_amp_manual_middle_testing_s1`. The name is recorded in `StationDataTable` the first time and is not changed if the station is renamed. The exact name is shown to superusers on the PLC configuration page and in the station dashboard.

**Columns.** Common columns: `id`, `event_uuid` (unique), `occurred_at`, `production_date`, `hour_bucket_start`, `hour_bucket_end`, `plc_id`, `production_result`, `cycle_start_at`, `cycle_time_seconds`, `received_at`, `tag_values_json`; indexes on `occurred_at`, `hour_bucket_start` and `production_result`. Then one nullable typed column per configured tag of that station only, named `<plc_id>__<tag_name>` (for example `plc_01__coil_short_mw3008`), so identical tag names on several PLCs never clash. `int16` tags become `SMALLINT` columns. A row carries values in the columns of the PLC that produced it; `tag_values_json` always keeps the complete reading.

**Lifecycle.** Tables are created and extended by `core/services/station_tables.py` through Django's schema editor (identifiers are validated and quoted for the active backend; no user text is interpolated into SQL). This happens automatically when:

- a station is created through the configuration API,
- a station's PLC workbook is imported (inside the same transaction as the configuration change),
- `sync_plc_config` bootstraps stations from JSON,
- the collector starts,
- an event is persisted (a no-op when nothing changed),
- you run `python manage.py sync_station_tables` (`--station-id`, `--include-inactive`, `--backfill`).

The synchronization is idempotent and additive only: it never drops a table or a column. Tags removed from the configuration keep their column (marked inactive in `StationDataColumn`) with all history; a tag that comes back reuses its old column; new tags add new nullable columns. Deactivating a station never removes its table. Concurrent synchronizations are serialized with a row lock on the station (PostgreSQL) or SQLite's write lock.

## Live PLC snapshots

On every poll (the station's `polling_interval_ms`) the collector upserts one `PLCLiveSnapshot` row per PLC with the latest tag values, the last successful read time, the last attempt time, the connection status (`CONNECTED`, `ERROR`, `DISCONNECTED`, `UNKNOWN`) and the last error. It is a single `INSERT … ON CONFLICT (plc) DO UPDATE` per station per poll, so the table never grows beyond one row per PLC. Each PLC is read and recorded independently; a failing PLC keeps its last known values with status `ERROR`. When the collector stops, its PLCs are marked `DISCONNECTED`. `PLCDevice.connection_status` is updated only when a PLC's status changes.

The API reports a `CONNECTED` snapshot as `STALE` once its last successful read is older than max(`LIVE_SNAPSHOT_STALE_SECONDS`, 3 × polling interval), so a stopped collector is never shown as live.

## Hourly production data

Each event stores `production_date`, `hour_bucket_start` and `hour_bucket_end`, computed from `occurred_at` in `PRODUCTION_REPORTING_TIMEZONE` (default `Asia/Kolkata`). Timestamps are stored timezone-aware (UTC in the database). Buckets are half-open intervals `[hour_bucket_start, hour_bucket_end)`: an event at 10:59:59.999 belongs to 10:00–11:00, one at 11:00:00 to 11:00–12:00, and 00:00:00 starts the new production date. A date filter covers local midnight to the next local midnight. Hourly totals are aggregated on demand from the individual events, which are never discarded. Events stored before this change are back-filled with their buckets by migration `0004`. If you change the reporting timezone later, buckets of existing events keep the timezone that was active when they were written.

## Cycle time

The event detector already requires idle → processing → PASS/FAIL per PLC. It now also records:

- **Processing start:** the first poll that observes the processing value after idle (`cycle_start_at`, wall clock).
- **Completion:** the poll that observes the PASS/FAIL value (`occurred_at`).
- **Cycle time:** the difference between the two observations on the monotonic clock (`time.monotonic()`), so system-clock changes cannot distort it.

The measurement resolution is one polling interval. `cycle_time_seconds` is stored as NULL, never estimated, when the processing start was not observed, a read failed or the PLC reconnected during the cycle, or two reads during the cycle were more than `CYCLE_TIME_MAX_POLL_GAP_FACTOR` × the polling interval apart. PASS/FAIL detection itself is unchanged; such cycles are still counted.

No PLC tag is used as a cycle-time source. The sample workbook contains a `Start_Time_MW438` tag, but its meaning and units are not documented, so it is stored like any other measurement and not interpreted.

### Ideal cycle time

### Station production schedule and idle detection

Open **Stations** (superuser) to configure, per production line, a default ideal cycle time and its shifts (name, start/end, working days, enabled) with breaks inside each shift. A station either inherits the line values or overrides them: the cycle time and the shift/break schedule are overridden independently (`cycle_time_mode` and `schedule_mode`, `INHERIT` or `CUSTOM`). Inherited values are read from the line at evaluation time, so a line change reaches every inheriting station at once; **Restore line defaults** removes a station's overrides. Times are plant-local in `PRODUCTION_REPORTING_TIMEZONE`; an end at or before the start continues into the next day and belongs to the start day's working day.

A station is IDLE once its configured **no-result alert threshold** has elapsed since its latest PASS/FAIL result, measured in eligible scheduled production time. The threshold is configured in minutes through the effective station schedule settings; it is independent of ideal cycle time. The clock runs only inside enabled shifts, outside enabled breaks and outside active maintenance. Outside a shift or during a break the clock pauses and the station shows OUTSIDE SHIFT or ON BREAK; without a positive configured timeout or enabled shift it shows NOT CONFIGURED and sends no notifications. The first push is sent when the threshold is reached and then every 120 further eligible seconds; a new result ends the episode. The dashboard status and `send_station_status_push` use the same calculation (`core/services/production_schedule.py`).

API (superuser, CSRF token required for session requests): `GET`/`PUT /api/v1/config/lines/<id>/production-schedule/` and `GET`/`PUT /api/v1/config/stations/<id>/production-schedule/` (the station response includes the `effective` configuration and its sources). Existing stations keep their own ideal cycle time as a CUSTOM override after migrating; no cycle time is invented, and no station is monitored until its line or the station has shifts.

`Station.ideal_cycle_time_seconds` is the expected time for one unit on one PLC of the station, from processing start to result. It is empty until a superuser sets it on the **PLC Configuration** page (select a station, then *Production analytics*) or through `PATCH /api/v1/config/stations/<id>/` with `{"ideal_cycle_time_seconds": 12.5}` (`null` clears it). It is never defaulted. When it is set, the station dashboard shows the ideal next to the measured average and a theoretical capacity of 3600 / ideal units per hour per PLC (× active PLCs for the station, assuming its PLCs run cycles in parallel). Without it the dashboard says that the ideal is not configured. ## Overall Equipment Effectiveness (OEE)

The Overview API calculates OEE per station for the selected reporting period and per reporting hour. It uses each station's effective ideal cycle time and effective production schedule; it does not apply one shared cycle time across a plant or line.

- **Availability (%)** = operating seconds ÷ net scheduled seconds × 100. Net scheduled seconds are enabled shift time less enabled breaks and recorded maintenance.
- **Performance (%)** = effective ideal cycle time in seconds × total PASS/FAIL cycles ÷ operating seconds × 100.
- **Quality (%)** = PASS cycles ÷ total PASS/FAIL cycles × 100.
- **OEE (%)** = Availability × Performance × Quality ÷ 10,000, because the components are percentages.

Hourly OEE is returned in each `/api/v1/dashboard/hourly/` bucket under `oee`, with Availability, Performance, Quality, OEE and the supporting time/output inputs. At station scope it uses that station's schedule and ideal cycle time. At line/plant scope it combines additive station inputs and recalculates the ratios; it does not average station percentages. The Overview dashboard displays an hourly OEE table alongside hourly production.

Idle time is inferred from gaps between consecutive production events on the same PLC. Only the part of each gap beyond the configured production idle threshold is counted, and that interval is distributed across reporting-hour boundaries. This is distinct from the physical machine-state signal and from the schedule-aware Station Status idle clock. Enabled breaks and recorded maintenance are excluded from net scheduled time. Current and future hours are shown as unavailable until a full hour is complete. OEE is also unavailable when a required input is missing, including ideal cycle time, an enabled shift schedule, positive net scheduled time, or operating time. Performance is not capped at 100%.

## Machine idle time and utilization

Machine idle time is separate from Ideal Cycle Time and Average Cycle Time, which are unchanged. It is measured only from a PLC signal that says whether the machine is running. PASS/FAIL event gaps are never used as machine idle time. The existing "idle time" column in the cycle-time table remains an event-gap figure (gaps beyond the 60-second threshold) and is unrelated.

| Metric | Meaning |
|---|---|
| Machine Running Time | Time the machine-state signal reported a configured *running* value |
| Machine Idle Time | Time the signal reported a configured *stopped* value |
| Unknown / Unmonitored Time | Time with no reliable signal: PLC disconnected or read failing, a value that is neither running nor stopped, or the collector not running. Time after now is not elapsed and is not counted |
| Monitored Time | Running + Idle (unknown time is excluded) |
| Machine Utilization | Running / Monitored × 100 (`null` when nothing was monitored) |
| Idle Percentage | Idle / Monitored × 100; utilization + idle percentage = 100 |

**Configuring the signal.** No machine-state signal exists in the shipped configuration and no memory address is assumed.

1. In the PLC Excel workbook, give the PLC's running/busy tag the Role `machine_state` (at most one per PLC; any even `MW` address). Each PLC and station can use its own tag and address.
2. On **PLC Configuration → Production analytics**, enter the station's *running values* and *stopped values* (comma-separated INT16 values, e.g. `1` and `0`) and, optionally, the idle-alert threshold in minutes. The same mapping is accepted by `PATCH /api/v1/config/stations/<id>/` as `{"machine_state_config": {"running_values": [1], "stopped_values": [0], "idle_alert_threshold_seconds": 900}}` (`null` turns machine state off) and by the private JSON bootstrap as a station-level `"machine_state"` object. Saving the mapping reloads running collectors.

Until both a `machine_state` tag and a mapping exist, the dashboard shows "Machine state tag not configured", reports no idle, running or utilization figures, and raises no idle alerts.

**Collection.** The collector reads the `machine_state` tag through the existing PLC adapter and station thread (no extra connection or thread), once per station `polling_interval_ms`, while the result tag keeps its faster polling. Each state change is stored once in `MachineStateInterval` (station, PLC, previous state, state, start, source tag, raw value, connection status, detail); unchanged samples only move the row's `last_observed_at` heartbeat forward. Time is counted only from `started_at` to `last_observed_at`, so a collector or backend that stops, crashes or restarts never credits the downtime to the previous state. A read failure closes the previous interval at its last successful observation and starts an `UNKNOWN` interval; after reconnection a fresh reading starts a new interval. If the heartbeat gap exceeds max(`LIVE_SNAPSHOT_STALE_SECONDS`, 3 × polling interval), the old interval is closed at its last observation and the gap stays unknown. A shorter gap, such as a configuration reload, continues the same interval.

**Aggregation.** Each PLC with a `machine_state` tag is one machine; the PLCs of a station are independent testers that each record their own production events, so their times are added (machine-seconds), not merged. Station, line and plant figures sum running, idle and elapsed machine time and then compute percentages, so utilization is weighted by monitored time, never an average of percentages. Intervals are split at reporting-hour boundaries in `PRODUCTION_REPORTING_TIMEZONE` using half-open hours (an idle period from 10:45 to 11:15 is 15 minutes in each hour), including across midnight. For every hour and for the day, running + idle + unknown = elapsed machine time.

**Idle alerts.** When a machine stays idle for longer than its station's threshold (default `MACHINE_IDLE_ALERT_THRESHOLD_SECONDS`, 15 minutes), the Overview shows a dismissible warning, for example *Machine Idle Alert: Middle Testing has been idle for 15m.*, with plant, line, PLC, idle start, threshold, current state and time. When the machine runs again it shows *Machine Recovered: Middle Testing has resumed production.* Alerts are derived from the stored intervals and keyed by idle episode and threshold, so each episode alerts once, a dashboard refresh never repeats it, and a collector restart does not create a duplicate. If the PLC becomes unreachable during an idle episode, its idle duration stops growing and the current state is shown as unknown. Notifications appear while the Overview page is open (they use its 4-second refresh); they are in-page notifications, not browser notifications, and they follow the selected scope (all plants by default).

## Production dashboard

The **Overview** page shows all plants by default. Filters (one row, above everything they scope):

1. **Plant** → populates **Production line** → populates **Station**. Changing a filter clears the selections below it. The breadcrumb under the title and the station names in *Station comparison* also navigate the hierarchy.
2. **Production date** (defaults to today in the reporting timezone; **Today** returns to the live day).

Every view shows units produced, PASS, FAIL, PASS rate, average measured cycle time, station-level OEE where its required inputs are available, and connected/total PLCs. The all-plants, plant and line views add asset counts, PLC connectivity by status and a station comparison of output, PASS rate and average cycle time against each station's own ideal. The station view adds the ideal cycle time and theoretical capacity, station details, each PLC's live status, last successful read and latest tag values, and output by PLC.

Charts (custom SVG, no extra dependency; each has a hover/keyboard readout and a table view):

- **Hourly production:** PASS and FAIL columns per hour.
- **Machine state:** running, idle and unknown machine-minutes per hour, with running time, idle time, utilization and unknown time cards under the production figures (see [Machine idle time and utilization](#machine-idle-time-and-utilization)).
- **Monthly production:** daily grouped bars for total production, PASS and FAIL, with a month selector and monthly totals. It is the final panel on the Overview page.
- **Cycle time:** measured hourly average; at station level against the configured ideal (dashed). Hours without measurements leave gaps.
- **PASS / FAIL split:** overall share plus a split per plant, line, station or PLC.
- **Station comparison** (or output by PLC on the station view).

The **Monthly production** panel appears at the bottom of the Overview page, after the recent-production table. Its month picker loads daily production, PASS and FAIL totals for the currently selected plant, line or station. The chart includes every calendar day in the selected month, including days with zero events, and shows month-level totals. The selected month is independent of the single-day Production date filter used by the other dashboard charts.

The page polls every 4 seconds while visible. A new refresh never starts while the previous one is outstanding, changing filters cancels the outstanding refresh, and requests time out after 15 seconds. The header shows the last successful refresh. After 12 seconds without one the page says updates are paused and keeps the last figures on screen. Empty periods show an explanation instead of empty charts. Signing in is required; PLC IP addresses, tag memory addresses and table names are shown to superusers only.



## Station Status and browser push notifications

Station Status is based on the latest PASS/FAIL production result across **all active PLCs assigned to a station**. It is a production-activity indicator, not a direct physical machine-state signal. PLC connectivity is reported separately.

The idle clock uses **eligible scheduled production time**, not raw wall-clock time. A station's no-result alert threshold is configured in minutes and is independent of ideal cycle time. The timeout can be inherited from the production line or overridden at station level. Only time inside an enabled shift counts. Configured shift breaks and active maintenance intervals are excluded, so the idle clock pauses during breaks, outside shifts, and maintenance.

| Status | Meaning |
|---|---|
| LIVE | A PASS/FAIL result exists and eligible idle time has not reached the effective threshold. |
| IDLE | Eligible idle time since the latest PASS/FAIL result has reached the effective threshold. |
| OUTSIDE SHIFT | The current time is outside an enabled production shift; the idle clock is paused. |
| ON BREAK | The current time is within an enabled shift break; the idle clock is paused. |
| MAINTENANCE | An active station maintenance interval is in progress; idle monitoring is paused. |
| NO DATA | The station has no recorded PASS/FAIL result yet; it does not generate an idle notification. |
| NOT CONFIGURED | A positive no-result alert timeout or enabled shift schedule is missing; idle monitoring and notifications are disabled. |

The first browser push is sent when the station reaches its effective idle threshold. Further notifications repeat every **120 eligible seconds** while the same idle episode continues. A new PASS/FAIL result resets the episode. Maintenance and station deactivation also end the current episode. The dashboard status endpoint and the dispatcher use the same schedule calculation in `core/services/production_schedule.py`.

### Enable browser push

1. From the repository root, create `.env` if it does not exist and generate the keys:

```powershell
Copy-Item .env.example .env
python scripts/generate_secrets.py
```

Skip `Copy-Item` if a root `.env` already exists. The generator creates a Django SECRET_KEY and a P-256 VAPID key pair, updates the corresponding values in `.env`, and writes the VAPID private PEM to `backend/vapid_private.pem`. The private-key path is stored in `WEB_PUSH_VAPID_PRIVATE_KEY`. Both secret files are excluded from Git. Run the generator once and retain the keys; replacing the VAPID pair means existing browser subscriptions must be recreated.

2. Install backend dependencies and apply migrations:

```powershell
cd backend
..\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py check
```

Migration `0009_station_status_push` creates browser push subscriptions and per-station notification checkpoints. `migrate` applies it along with any earlier unapplied migrations.

3. Start Django as usual. Run the station push dispatcher in a **separate terminal** and keep it running:

```powershell
cd backend
..\.venv\Scripts\Activate.ps1
python manage.py send_station_status_push
```

The dispatcher checks every 5 seconds by default. It persists each station idle episode and next due time in the database, so its schedule survives process restarts. Run only one dispatcher process per database. For a single diagnostic pass use `python manage.py send_station_status_push --once`.

4. Run Angular at `http://localhost:4200` (or serve it over HTTPS outside local development), sign in, and select **Enable push notifications** on the Overview page. Allow browser notifications when prompted. Push requires a secure context: HTTPS in deployment or localhost for local development. The browser must support Service Workers and the Push API.

5. The public-key and subscription API endpoints require an authenticated session. Subscriptions are stored per authenticated user; each subscription receives station IDLE notifications only for plants or production lines assigned to that user's role. Users can disable notifications from the same Overview control.

6. If subscription fails, confirm the root `.env` has non-empty VAPID values and that the private PEM path exists; restart Django after changing `.env`; allow notifications for the exact frontend origin; and confirm `/sw.js` is served successfully. In DevTools → Network, inspect `GET /api/v1/notifications/push/public-key/` and `POST /api/v1/notifications/push/subscription/`. The public-key endpoint returns 503 when the VAPID public key is missing; both endpoints require login. A 403 on the POST can indicate a session/CSRF problem; a 400 means the subscription payload failed validation.

**Important:** This status is a production-activity inference, not a confirmed physical machine state. If the collector/PLC is disconnected, the station may become IDLE because no result arrives; the separate PLC communication column helps distinguish that situation. Push delivery is dependent on browser permission, valid VAPID keys, internet access to the browser push service, and the dispatcher process remaining active.


## Automated email notifications

Email monitoring runs in a dedicated Django management-command process. It is independent of the Angular browser and should be kept running separately from Django and the PLC collector.

### Station idle escalation

The monitor evaluates station production inactivity using the station/line shift schedule. Time outside configured shifts and scheduled breaks does not accrue. Maintenance intervals pause and close the current idle episode; after maintenance ends, a new eligible idle episode is considered. Escalation defaults are:

| Eligible idle time | Recipients |
|---:|---|
| 15 minutes | Assigned Line Head and Maintenance users |
| 30 minutes | Assigned HOD / Manager |
| 45 minutes | Assigned Production Head |
| 60 minutes | Assigned Plant Head |

Recipients are resolved from active user accounts, role assignments, and the relevant plant/line scope. Each recipient/level delivery is recorded so successful emails are not repeatedly sent on each monitor poll. Failed deliveries are retained for retry with backoff. Missing recipients are reported in the monitor log; configure the required user email addresses and assignments before relying on the escalation chain.

### PLC disconnection

Each active PLC is monitored independently using its live communication snapshot. The default alert threshold is 30 eligible shift minutes. The timer accrues only during configured shift time, excluding scheduled breaks, and does not depend on station ideal cycle time. PLC disconnection notifications are sent to active Django Super Users with valid email addresses. If no eligible Super User email address exists, the monitor logs the missing recipient and cannot deliver the alert.

### Configure SMTP and monitor flags

Copy the repository-root `.env.example` to `.env` and configure the email section. Gmail SMTP uses an App Password when the account and organization permit it; do not use the normal account password. For Google Workspace accounts, administrator policy may restrict App Passwords or require an approved SMTP relay.

Example Gmail STARTTLS configuration:

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
EMAIL_HOST_USER=your-account@example.com
EMAIL_HOST_PASSWORD=your-16-character-app-password
DEFAULT_FROM_EMAIL=IIoT Alerts <your-account@example.com>
EMAIL_TIMEOUT=20

STATION_IDLE_EMAIL_ENABLED=false
STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS=30
STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS=900
STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS=1800
STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS=2700
STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS=3600

PLC_DISCONNECTION_EMAIL_ENABLED=false
PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS=1800
PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS=30
```

Keep the feature flags disabled until SMTP delivery and recipient resolution have been tested. The four station thresholds must be positive and strictly increasing. To test in a local development environment, temporarily reduce the threshold variables (for example, 30/60/90/120 seconds), then restore production values. These are email escalation thresholds; they do not change ideal cycle time or the separate browser push cadence.

When the flags and recipients are configured, run migrations and start the monitor from the `backend` directory:

```powershell
python manage.py migrate
python manage.py run_email_monitor --once
python manage.py run_email_monitor
```

Use `--once` for one diagnostic pass; without it, the command runs continuously (30 seconds by default). Use `--interval 10` to override the loop interval. Run only one monitor process against a given local database. The monitor remains active when the dashboard browser is closed.

### Email notification history

Authenticated users can inspect notifications at `GET /api/v1/notifications/email/history/`. The endpoint returns recent records, with a maximum requested page size of 200. Super Users can see recipient addresses and delivery errors; other users receive records filtered to their assigned line scope and do not see recipient addresses.

### SMTP troubleshooting

- `SMTPServerDisconnected` during login means the server connection is closing before message delivery; it does not prove that the password is accepted. Confirm the loaded password, use a provider-approved App Password or relay, and check Workspace restrictions.
- A successful TCP test to port 587/465 proves only that the port is reachable, not that SMTP authentication succeeds.
- Gmail STARTTLS uses port 587 with `EMAIL_USE_TLS=true` and `EMAIL_USE_SSL=false`. Implicit SSL is an alternative on port 465 with `EMAIL_USE_TLS=false` and `EMAIL_USE_SSL=true`; do not enable both modes together.
- Never commit `.env`, SMTP credentials, App Passwords, or private keys.


## Per-PLC failure-state mappings

Failure analysis mappings are configured per PLC tag rather than relying on one station-wide mapping. The PLC Excel import template includes an optional `State_Mapping_JSON` column. Enter a JSON object mapping raw PLC values to semantic states/failure reasons, for example `{"0":"PASS","1":"Open Circuit","2":"Short Circuit"}`. The tag must be enabled for failure analysis to contribute to the failure-reason breakdown. The import preview validates the JSON before confirmation.

When a failed production event is persisted, the collector snapshots the active eligible tag configuration and its mapping into `ProductionEvent.failure_tag_config_snapshot`. Analytics use that immutable event-time snapshot so later changes to tag configuration do not silently reclassify historical failures. Events created before this feature have no reliable per-tag historical snapshot and are not reconstructed using current mappings; older records may therefore remain unclassified. Use the `diagnose_unclassified_failures` command to inspect recent failures that remain unclassified.

## Analytics API

All endpoints are `GET`, require an authenticated session (or HTTP Basic, as for the rest of the API) and accept the scope parameters `plant_id`, `line_id` or `station_id` (database ids; the most specific one wins and they must belong together) plus `date_from` / `date_to` (`YYYY-MM-DD`, local reporting dates, default today, at most `DASHBOARD_MAX_RANGE_DAYS`). Invalid parameters return 400; unknown ids return 404.

| Endpoint | Returns |
|---|---|
| `/api/v1/dashboard/hierarchy/` | Active plants → lines → stations with ideal cycle time and PLC counts; reporting timezone and today's date |
| `/api/v1/dashboard/summary/` | Totals, PASS/FAIL, PASS rate, cycle-time average/min/max, ideal and capacity (station scope), station-level OEE components and time inputs, asset counts, PLC connectivity by status, collector status, breakdown by the next level, per-station performance |
| `/api/v1/dashboard/hourly/` | Every hour bucket of the period (zero-filled) with totals, PASS/FAIL and average cycle time |
| `/api/v1/dashboard/monthly-production/` | Daily production, PASS and FAIL counts for the selected `month=YYYY-MM` and current plant/line/station scope; every calendar day is returned, including zero-count days |
| `/api/v1/dashboard/station-live/` | Active PLCs in scope with effective status (including `STALE`), last read times, last error and latest tag values |
| `/api/v1/dashboard/recent-events/` | Latest events in scope and period; `limit` 1–100 (default 20); tag values at station scope |
| `/api/v1/dashboard/machine-utilization/` | `status` (`available` / `not_configured`), configured stations and machines, running / idle / unknown / monitored / elapsed seconds with utilization and idle percentages for the period and for every hour (plus hourly production and average cycle time), and current idle alerts in scope |
| `/api/v1/dashboard/production-inactivity/` | Schedule-aware Station Status for each active station in scope, latest PASS/FAIL result, eligible idle duration, effective idle threshold, schedule state and next notification time |
| `/api/v1/dashboard/station-maintenance/` | Reads station maintenance state and accepts maintenance start/end updates for stations in the caller's authorized scope |

Ideal cycle time: `GET`/`PATCH /api/v1/config/stations/<id>/` (superuser, CSRF token required for session requests). `GET /api/v1/config/stations/?line_id=` and `POST /api/v1/config/stations/` also return and accept `ideal_cycle_time_seconds`.

## Upgrading an existing installation

```powershell
cd backend
python manage.py migrate
python manage.py sync_station_tables --backfill
```

`python manage.py migrate` is the supported upgrade step and applies every migration not yet recorded in the database. The current migration chain includes:

- `0007_machine_state`: machine-state tag role, station `machine_state_config`, and `MachineStateInterval`.
- `0008_station_inactivity_threshold`: per-station production-result inactivity threshold configuration.
- `0009_station_status_push`: browser push subscriptions and persisted station idle-notification checkpoints.
- `0010_station_maintenance`: station maintenance start/end fields.
- `0011_production_schedule`: line-level ideal cycle time, inherited/custom station modes, production shifts and shift breaks.
- `0012_station_cycle_time_mode_backfill`: backfills existing station cycle-time configuration into the new mode model.
- `0013_station_cycle_time_mode_constraint`: enforces consistency between station cycle-time overrides and configuration modes.
- `0014_station_maintenance_intervals`: records maintenance episodes as intervals with database integrity constraints.
- `0015_user_management_hierarchy`: manager relationships, WhatsApp contact numbers and role hierarchy updates.

Earlier migrations also add production analytics fields and hour-bucket backfill. Existing station production tables are not dropped by these migrations. After migrating, run `python manage.py sync_station_tables --backfill` if an older installation needs its per-station physical tables created or populated; the command skips rows already copied and can be re-run.

## Authentication and access

- Angular uses Django session authentication. CSRF protection is enabled for state-changing requests.
- Authorization is enforced by the Django API for every request; hiding a frontend control is not treated as a security boundary.
- PLC hierarchy configuration, PLC/tag management, and workbook import remain restricted to Django Super Users.
- An authenticated account without a `UserProfile` and an explicit access assignment is denied dashboard, user-management and station-maintenance access.

### User hierarchy

```text
Super User
  └── Plant Head
        └── Production Head
              └── HOD / Manager
                    ├── Line Head
                    └── Maintenance
```

| Role | Dashboard data scope | User administration | Operational permissions |
|---|---|---|---|
| **Super User** | All active plants, lines and stations | Creates Plant Heads; can manage all profiles and change role/scope assignments | Full system access; PLC configuration, schedule editing, maintenance updates; receives all station notifications |
| **Plant Head** | Assigned plant(s), including their active lines and stations | Creates Production Heads only | Can edit production schedules and station maintenance in assigned plants |
| **Production Head** | Assigned plant(s), including their active lines and stations | Creates HOD / Managers only | Can edit production schedules and station maintenance in assigned plants |
| **HOD / Manager** | Explicitly assigned production lines and their stations | Creates Line Heads and Maintenance users only | Can edit schedules and station maintenance in assigned lines |
| **Line Head** | Explicitly assigned production lines and their stations | Cannot create users | Dashboard and schedule read access; cannot edit schedules or maintenance |
| **Maintenance** | Explicitly assigned production lines and their stations | Cannot create users | Dashboard and schedule read access; can start/end maintenance for stations in assigned lines |

Plant Head and Production Head access is represented by assigning all active production lines in each selected plant. HOD / Manager automatically inherits the Production Head's complete plant scope and does not need an individual line assignment. The API expands the inherited plant anchor to active lines in that plant. Line Head and Maintenance users are restricted to the specific line IDs selected by their HOD / Manager.

Managers can create only the next role in the hierarchy. A HOD / Manager can choose either Line Head or Maintenance. The superuser creates the initial Plant Head account and assigns one or more plants. Normal managers can edit details and activate/deactivate only their direct reports; role and scope changes are reserved for Super Users. A manager with subordinate accounts cannot have their role/scope changed or be deleted until those accounts have been reassigned or removed.

### Password changes

Every signed-in user can change their own password in **Settings** using their current password. The API endpoint is `POST /api/v1/auth/password/change/`; Django's configured password validators are applied and the current session remains active. Super Users can reset any account password, including accounts without a UserProfile. Every manager can reset passwords for any account below them in the reporting hierarchy (not peers or managers above them) from **Settings**. Delegated resets require a new password and confirmation and never reveal an existing password. The temporary initial password returned when a new user is created is displayed once in User Management; the user should replace it after signing in.

### API scope enforcement

Dashboard hierarchy, summary (including station OEE components), hourly, monthly, live status, recent events, machine utilization, production inactivity, schedule and station-maintenance APIs apply the user's assigned scope. Requests for an unassigned plant, line or station are rejected. Plant-scoped roles can view plant-level aggregates; line-scoped roles must select an assigned line and cannot request a plant-wide aggregate.

Schedule edits are permitted to Super User, Plant Head, Production Head and HOD / Manager. Maintenance status changes are permitted to Super User, Plant Head, Production Head, HOD / Manager and Maintenance. Line Head and Maintenance schedule access is read-only. PLC configuration remains Super User only.

Station IDLE browser push notifications follow the same scope: Plant Head / Production Head receive notifications for assigned plants; HOD / Manager, Line Head and Maintenance receive notifications for assigned lines. Super Users receive all notifications. Users without a profile or with no matching scope receive none.

**Upgrade note:** This feature reuses the existing `Role` and `UserProfile` models and does not add a database migration. After deploying it, sign in as a Django Super User and create the initial Plant Head account(s) through User Management. Existing non-superuser accounts that do not have a role profile and assigned scope must be assigned one before they can use the operational dashboard.

## Tests and build checks

Run backend tests from the `backend` directory:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

The tests use SQLite by default. To run them against PostgreSQL, set `DB_ENGINE=postgresql` and the `DB_*` variables in `.env` (the database user needs permission to create the test database).

Run frontend checks from the `frontend` directory:

```powershell
npm install
npm test -- --watch=false
npm run build
```

See [commands.md](commands.md) for the command reference, including environment/version checks, backend management commands, PLC diagnostics, push dispatch, and frontend scripts.

The backend suite covers API behavior, PLC Excel validation/replacement, collector event detection, cycle timing, dual persistence and duplicate prevention, station table creation/extension, live snapshots, hour buckets including midnight and hour boundaries, plant/line/station aggregation, date filtering, schedule-aware status transitions and notification timing, VAPID subscription API behavior, maintenance intervals, production schedules, and role/scope permissions. The frontend suite covers hierarchy loading, cascading filters, API integration, chart rendering, polling, empty states, maintenance/schedule workflows, user management and error handling. A passing automated test suite does not replace hardware-in-the-loop testing or production security review.

### Mock PLC testing

1. Set `COLLECTION_ENABLED=true` and `PLC_MODE=mock` in `.env`, then start `python manage.py runserver 127.0.0.1:8000`.
2. Open the dashboard and select a station. Each PLC should show **Connected** with values updating every poll and a recent *Last successful read*.
3. Stop Django: after 12 seconds the dashboard says live updates are paused and keeps the last figures on screen.
4. Start Django again with `COLLECTION_ENABLED=false`: the PLCs show **Disconnected** (the collector marked them on shutdown), and PLCs whose last reading is older than the stale threshold show **No recent reading**.

The mock adapter holds every tag at 0 and does not simulate production, so no production events appear in mock mode. The full idle → processing → PASS/FAIL path, cycle timing and both persistence targets are exercised by the automated tests (`collector/tests/test_live_snapshots.py`, `test_cycle_time.py`, `test_event_persistence.py`).

### Siemens PLC testing

Only after the station, addresses, trigger tag and network access have been reviewed:

1. Set `PLC_MODE=siemens` and `COLLECTION_ENABLED=true`, start Django and watch the log for `Starting collector for station …`.
2. Confirm on the station dashboard that each PLC is **Connected** and that the latest values match the PLC (for example in TIA Portal watch tables).
3. Run one real unit: the result tag must go 0 → 3 → 1 or 2. A new row should appear under *Recent production* with a cycle time close to the observed processing time, the hour chart should increase, and the station's `production_station_*` table should contain the row.
4. Disconnect one PLC's network cable: only that PLC should change to **Connection error**; reconnecting should restore it after the reconnect interval.

## Troubleshooting

### Dotenv parsing warnings

The root `.env` must use standard dotenv assignment syntax:

```dotenv
CORS_ALLOWED_ORIGINS=http://localhost:4200,http://127.0.0.1:4200
CORS_ALLOW_CREDENTIALS=true
CSRF_TRUSTED_ORIGINS=http://localhost:4200,http://127.0.0.1:4200
```

Use `=`, not YAML-style `:`. The Django settings parse comma-separated origins into lists.

### Frontend cannot reach Django

- Confirm Django is listening on `127.0.0.1:8000`.
- Use the same hostname on both sides: `localhost` for both, or `127.0.0.1` for both. Browser session cookies are host-specific.
- Confirm the frontend origin is present in both CORS and CSRF trusted origin settings.
- Restart Django after changing `.env`.

### Port 4200 is already in use

Angular may select another available port. Open the URL printed by `ng serve` and add that origin to the CORS and CSRF settings if necessary.

### PLC import reports missing columns

Ensure the workbook has a worksheet named `PLC_Tags` and includes all ten required column names. Column matching is case-insensitive, but spelling must be correct.

### Collector does not start

- Confirm `COLLECTION_ENABLED=true`.
- Confirm at least one active station has active PLC and tag configuration in the database.
- Check `PLC_MODE` and the collector logs.
- Keep collection disabled while diagnosing configuration or network problems.

### Browser push subscription cannot be enabled

- Confirm `.env` is at the repository root and Django was restarted after it changed.
- Run `python scripts/generate_secrets.py` for first-time key generation. Check that `WEB_PUSH_VAPID_PUBLIC_KEY` is populated and `WEB_PUSH_VAPID_PRIVATE_KEY` points to the existing `backend/vapid_private.pem`.
- Confirm the user is signed in and has granted notification permission for the exact frontend origin.
- Use localhost for local development or HTTPS for deployed frontend origins. Service Workers and Push API require a secure context.
- Confirm `/sw.js` is served as JavaScript by the frontend origin rather than returning an HTML fallback or 404.
- Inspect DevTools → Network: public-key 503 means the VAPID public key is missing; 401 means the session is not authenticated; subscription 403 commonly indicates CSRF/session failure; subscription 400 means the posted Push API subscription payload is invalid.
- Keep `send_station_status_push` running in one process per database. Subscription can succeed without the dispatcher, but notifications will not be delivered until it is running.

## Security notes

- Never commit `.env`, `backend/vapid_private.pem`, `config/plc_config.json`, real PLC IPs, passwords, collector tokens, or other secrets.
- Use a unique strong `DJANGO_SECRET_KEY` and retain the generated VAPID key pair; do not rotate VAPID keys casually because existing browser subscriptions are tied to the public key.
- Do not expose Django's development server to the public internet.
- Use HTTPS, hardened Django settings, restricted network access, backups, and a production-grade server before deployment.
- Restrict PLC network access to authorized collector hosts and use read-only communication wherever supported.
- Review user roles and API permissions before enabling production operations.

## Repository

- **Repository:** https://github.com/avviiiral/Live-PLC-Dashboard
- **Default branch:** `main`

---

Built for configurable, reliable, and locally controlled industrial production monitoring.


## Automated email notifications

This feature branch adds a separate SMTP email monitor. Station idle email escalation uses the existing schedule-aware Station Status calculation and excludes scheduled breaks and maintenance. PLC outage monitoring is independent for every PLC and reads the existing `PLCLiveSnapshot` communication state; missing production results are never used as proof of a PLC outage.

### SMTP configuration

Copy `.env.example` to the repository-root `.env`, then set the SMTP fields. For Gmail, use a Google App Password (not your normal account password) when the Google account has App Passwords enabled. Organizational SMTP servers can be configured by setting `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS` / `EMAIL_USE_SSL`, `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD`. Never commit `.env` or SMTP credentials.

Keep `STATION_IDLE_EMAIL_ENABLED=false` and `PLC_DISCONNECTION_EMAIL_ENABLED=false` until the SMTP server and user recipient email addresses have been verified. Enable them only after confirming the recipient mapping.

The default station escalation intervals are configured separately as `STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS=900`, `..._2_SECONDS=1800`, `..._3_SECONDS=2700`, and `..._4_SECONDS=3600`. Values must be strictly increasing. The PLC alert threshold is `PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS=1800`. Monitor polling intervals are configurable independently and default to 30 seconds.

### Station idle escalation

A continuous confirmed station IDLE episode escalates once per level: 15 minutes to the assigned Line Head and relevant Maintenance users; 30 minutes to the relevant HOD / Manager; 45 minutes to the relevant Production Head; 60 minutes to the relevant Plant Head. The service uses the station status schedule (configured shifts, breaks and maintenance) and does not classify `NO_DATA`, `NOT_CONFIGURED`, outside-shift or break states as idle. A new PASS/FAIL result closes the current episode. Maintenance pauses and ends the current email episode; after maintenance ends a fresh idle episode begins.

### PLC disconnection

Each active PLC is monitored independently from its live communication snapshot. Only active Super User accounts with valid email addresses receive the alert. Thirty eligible working minutes are accumulated across configured shifts and exclude scheduled breaks. The counter is persisted so monitor restarts do not discard its accumulated time. Reconnection closes the episode; a subsequent disconnect creates a new episode.

### Database and monitor

Apply migrations from the backend directory:

```powershell
cd backend
python manage.py migrate
```

Run the email monitor in a separate terminal (it remains active when Angular is closed):

```powershell
cd backend
python manage.py run_email_monitor
```

Run one pass without keeping the process running:

```powershell
python manage.py run_email_monitor --once
```

Stop the continuous monitor with `Ctrl+C`. Do not start multiple monitor processes against the same database.

### Notification history UI

After signing in, open **Email Notifications** from the left navigation. The page shows the latest 100 recipient delivery records and their Sent / Failed / Pending status. Super Users can inspect recipient addresses and full delivery errors. Other users only see records for their assigned operational scope; recipient email addresses remain hidden.

### Local verification

Use Django's locmem backend during tests; it does not contact SMTP:

```powershell
cd backend
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test core.tests.test_email_notifications
python manage.py test
```

For real SMTP verification, configure credentials locally, enable one monitor at a time and start `run_email_monitor`. A successful Django process start does not prove SMTP connectivity. Check application logs and the persisted email delivery log rows when delivery fails.
 
## Data-driven failure reason classification

Failure-reason analytics uses immutable configuration captured with each production event. The snapshot records dynamically discovered result-role and measurement-role tags, their inclusion settings, the master-result mapping, and one common station-level measurement mapping. The master result is discovered by role, not by a hardcoded tag name. Its mapping comes from the tag's own state mapping when configured, otherwise from `event_detection_config.result_mapping`. All included measurement tags use `event_detection_config.measurement_result_mapping`; only values mapping to `FAIL` are returned as reasons, and only when the master result maps to `FAIL`. Older snapshots without station-level metadata continue using their captured per-tag mappings. Existing event snapshots are not rewritten.
