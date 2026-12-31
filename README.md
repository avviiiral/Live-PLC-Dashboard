# Live PLC Dashboard — IIoT 4.0

A configurable Industrial IoT application for collecting data from PLC-connected production stations, recording PASS/FAIL production cycles, and presenting production, quality, machine-state, availability, and notification information.

The repository contains a Django REST backend, an Angular frontend, and a database-backed PLC collector. It is intended for local or on-premises operation. PLC addresses, tag definitions, credentials, and other site-specific values belong in private local configuration and must not be committed.

> **Implementation scope on this branch:** plant/line/station hierarchy; session authentication and role-scoped access; Siemens S7 and mock adapters; Excel and private-JSON PLC configuration; independent PLC event detection; live PLC snapshots; a central production-event ledger and one physical production table per station; measured cycle time; hourly and monthly analytics; station-level OEE; machine-state utilization; shift and break scheduling; maintenance intervals; schedule-aware Station Status and browser push; automatic station-idle, PLC-disconnection, and calibration-per-piece email monitoring; delivery history for station-idle and PLC-disconnection emails; and event-time PLC-tag snapshots for failure-reason classification. The application stores WhatsApp contact numbers but does not send WhatsApp messages. Automated tests use mock PLCs and fake PLC clients; they do not validate a live factory network or physical PLC installation.

## Contents

- [Architecture](#architecture)
- [Technology stack](#technology-stack)
- [Repository layout](#repository-layout)
- [Prerequisites](#prerequisites)
- [Quick start](#quick-start--windows-powershell)
- [Environment configuration](#environment-configuration)
- [PLC configuration](#plc-configuration)
- [Collector and production-event behavior](#collector-and-production-event-behavior)
- [Database and station production tables](#database-and-station-production-tables)
- [Production dashboard](#production-dashboard)
- [Cycle time and ideal cycle time](#cycle-time-and-ideal-cycle-time)
- [Production schedule and Station Status](#production-schedule-and-station-status)
- [Overall Equipment Effectiveness](#overall-equipment-effectiveness-oee)
- [Physical machine state and utilization](#physical-machine-state-and-utilization)
- [Failure-reason classification](#failure-reason-classification)
- [Automated email notifications](#automated-email-notifications)
- [Browser push notifications](#browser-push-notifications)
- [Authentication and role permissions](#authentication-and-role-permissions)
- [API reference](#api-reference)
- [Upgrade and validation](#upgrade-and-validation)
- [Troubleshooting](#troubleshooting)
- [Security and deployment notes](#security-and-deployment-notes)

## Architecture

```mermaid
flowchart LR
    PLC[Siemens S7 PLCs]
    Runtime[Collector runtime<br/>one station runner per station]
    Snap[(PLCLiveSnapshot<br/>one row per PLC)]
    Ledger[(ProductionEvent<br/>central event ledger)]
    StationTable[(One production_station table<br/>per station)]
    API[Django REST API]
    UI[Angular dashboard]
    Email[Email monitor subprocess]
    Push[Browser push dispatcher]

    PLC -->|Read-only polling| Runtime
    Runtime -->|Upsert latest read| Snap
    Runtime -->|Completed PASS/FAIL cycle| Ledger
    Runtime -->|Same event UUID| StationTable
    Snap --> API
    Ledger --> API
    API <--> UI
    Email -->|SMTP| Recipients[Configured recipients]
    Push -->|Web Push| Browsers[Subscribed browsers]
```

- **Frontend:** Angular renders the authenticated Overview, PLC Configuration, Stations, User Management, and Email Notification History pages.
- **Backend:** Django and Django REST Framework provide session authentication, CSRF protection, role/scope authorization, configuration APIs, persistence, and analytics.
- **Collector:** The custom Django `runserver` command starts the collector runtime when `COLLECTION_ENABLED=true`. The runtime loads active PLC/tag definitions from the database and manages one station runner for each configured active station. A station runner maintains independent PLC adapters and result detectors for the station's PLCs.
- **Email monitor:** The same custom `runserver` command starts the email-monitor management command as a child process when at least one email feature flag is enabled. The monitor is not started from `AppConfig.ready()`. It is stopped when the Django development server exits.
- **Browser push:** Station Status push delivery is handled by the separate `send_station_status_push` management command. It is not the same process as the email monitor.
- **Database:** SQLite is the default local database. PostgreSQL is supported through Django database settings.
- **Configuration source:** the optional private `config/plc_config.json` file is used only to bootstrap configuration. After import, active database records are the runtime source of truth.

The collector writes each successful PLC poll to that PLC's live snapshot. It writes a production event only after the configured event detector accepts a new PASS or FAIL result. The same event UUID is used for the central ledger and the station's physical table, preventing duplicate production rows when persistence is retried.

## Technology stack

| Area | Technology |
|---|---|
| Frontend | Angular 22, TypeScript 6, RxJS |
| Backend | Python 3.11+, Django 5.2, Django REST Framework |
| Database | SQLite or PostgreSQL |
| PLC communication | python-snap7 / Siemens S7 and a mock adapter |
| Configuration import | openpyxl (.xlsx) |
| Authentication | Django session authentication, CSRF protection |
| API | REST endpoints under /api/v1/ |
| Browser notifications | Service Worker, Push API, VAPID |
| Email | Django email backend / configured SMTP relay |

## Repository layout

```text
Live-PLC-Dashboard/
├── backend/
│   ├── collector/
│   │   ├── adapters/             # Mock and Siemens S7 adapters
│   │   ├── management/commands/  # PLC diagnostics
│   │   ├── services/             # Station runner, polling, detection, persistence
│   │   └── tests/
│   ├── core/
│   │   ├── api/                  # Authentication, analytics, configuration, RBAC
│   │   ├── management/commands/  # runserver, email monitor, push, sync and diagnostics
│   │   ├── migrations/
│   │   ├── services/             # Analytics, schedules, email, PLC and table services
│   │   ├── templates/emails/     # HTML email templates
│   │   └── tests/
│   ├── docs/
│   │   └── email-monitor.md
│   ├── project_config/           # Django settings and URL configuration
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── src/app/pages/            # Overview, configuration, stations, users, email history
│   ├── src/app/services/         # API and authentication services
│   ├── src/testing/              # Shared fixtures
│   ├── package.json
│   └── package-lock.json
├── config/
│   └── plc_config.json           # Private local bootstrap file; create locally
├── docs/
│   └── PLC_CONFIGURATION_UPLOAD.md
├── scripts/
│   └── generate_secrets.py
├── .env.example
├── commands.md
└── README.md
```

## Prerequisites

- Windows 10/11 or a compatible Python/Node development environment.
- Python 3.11 or newer.
- Node.js and npm compatible with the committed frontend lock file. The package manifest specifies npm 11.12.1.
- Git.
- For physical PLC operation: reachable Siemens S7 PLCs, authorized read access, validated rack/slot settings, and the correct network route.
- PostgreSQL only when PostgreSQL is selected instead of the default SQLite database.

## Quick start — Windows PowerShell

The branch being documented is `feature/oee-net-scheduled-operating-time-2026-12-28`. To reproduce this branch before it is merged:

### 1. Clone and switch to the branch

```powershell
git clone https://github.com/avviiiral/Live-PLC-Dashboard.git
cd Live-PLC-Dashboard
git fetch origin
git switch feature/oee-net-scheduled-operating-time-2026-12-28
git pull --ff-only origin feature/oee-net-scheduled-operating-time-2026-12-28
```

For a checkout that already exists, run `git fetch origin`, switch to the target branch, and fast-forward it from that same remote branch. Do not pull `origin main` into this feature branch as part of the normal update command.

### 2. Create the root environment file and secrets

Run from the repository root:

```powershell
Copy-Item .env.example .env
python scripts/generate_secrets.py
```

Skip `Copy-Item` when a local `.env` already exists. The generator creates a Django secret and a P-256 VAPID key pair, updates the root `.env`, and writes the VAPID private PEM to `backend/vapid_private.pem`. The root `.env` and private PEM are excluded from Git. Generate keys once for a new environment and retain them; replacing VAPID keys requires existing browsers to subscribe again.

For the first local setup, use safe settings:

```dotenv
DJANGO_DEBUG=true
DB_ENGINE=sqlite
SQLITE_PATH=backend/db.sqlite3
COLLECTION_ENABLED=false
PLC_MODE=mock
STATION_IDLE_EMAIL_ENABLED=false
PLC_DISCONNECTION_EMAIL_ENABLED=false
```

The committed `.env.example` currently sets `COLLECTION_ENABLED=true`; set it to `false` until the database and PLC configuration have been checked. Email flags are disabled by default. Do not enable them before SMTP and recipient configuration are ready.

### 3. Create the Python environment and migrate Django

Run from the repository root:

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

Use an installed Python version that satisfies the project requirement if Python 3.12 is not available. `sync_station_tables` creates or extends station tables for stations already in the database. It is idempotent and does not delete historical tables or columns.

### 4. Start Django

From the `backend` directory:

```powershell
python manage.py runserver 127.0.0.1:8000
```

This repository overrides Django's standard `runserver` command:

- `COLLECTION_ENABLED=true` starts the in-process PLC collector runtime.
- If any of `STATION_IDLE_EMAIL_ENABLED`, `PLC_DISCONNECTION_EMAIL_ENABLED`, or `CALIBRATION_PER_PIECE_EMAIL_ENABLED` is true, the email monitor starts as a child process.
- When the server exits, the email monitor child is terminated and the collector runtime is stopped.
- The auto-started monitor is not duplicated by Django's autoreloader watcher process.

Use `--no-email-monitor` to run the server without automatic email monitoring. Use `--email-monitor-interval 15` to override the monitor polling interval for that server session. The email monitor is not started when all email feature flags are false.

### 5. Install and start Angular

Open a second PowerShell terminal:

```powershell
cd path\to\Live-PLC-Dashboard\frontend
npm ci
npm start
```

Open `http://localhost:4200`. If Angular chooses another port, use the URL printed in the terminal. Add a non-default frontend origin to both `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` in the root `.env`, then restart Django.

### 6. Sign in and configure a station

Sign in using the Django superuser created above. The Configuration page and PLC workbook import are restricted to superusers. Create or select the plant, line and station, configure the station's event-detection settings, download the workbook template, preview the populated workbook, and confirm it. Keep physical collection disabled until the stored configuration has been reviewed.

## Environment configuration

Django loads the root-level `.env` file using `python-dotenv`. The supported settings below are read by `backend/project_config/settings.py` unless noted otherwise.

| Variable | Purpose | Default / behavior |
|---|---|---|
| `DJANGO_SECRET_KEY` | Django signing secret | Required; placeholder value is rejected |
| `DJANGO_DEBUG` | Development debug mode | `false` when unset |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated allowed hosts | `localhost,127.0.0.1` |
| `DB_ENGINE` | Database backend | `sqlite`; PostgreSQL also supported |
| `SQLITE_PATH` | SQLite database path | `backend/db.sqlite3`, relative to repository root |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection | Used when `DB_ENGINE=postgresql` |
| `COLLECTION_ENABLED` | Start collector through custom `runserver` | `false` when unset; `.env.example` sets `true` |
| `PLC_MODE` | Collector adapter mode | `mock`; valid values are `mock` or `siemens` |
| `PRODUCTION_REPORTING_TIMEZONE` | Production date, hour buckets, and shift timezone | `Asia/Kolkata`; must be a valid IANA timezone |
| `LIVE_SNAPSHOT_STALE_SECONDS` | Minimum age before a connected PLC snapshot is considered stale | `15`; effective value is max(this value, 3 × station polling interval) |
| `DASHBOARD_MAX_RANGE_DAYS` | Maximum inclusive date range for dashboard analytics | `31` |
| `CYCLE_TIME_MAX_POLL_GAP_FACTOR` | Maximum allowed gap between PLC result reads for a measured cycle | `5` × the result polling interval |
| `MACHINE_IDLE_ALERT_THRESHOLD_SECONDS` | Default physical machine-state idle alert threshold | `900` seconds; station mapping may override it |
| `SQLITE_WAL` | Enable SQLite WAL journal mode | `false` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins | localhost and 127.0.0.1 port 4200 |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated trusted frontend origins | Defaults to configured CORS origins |
| `WEB_PUSH_VAPID_PUBLIC_KEY` | Browser push public key | Generated by `scripts/generate_secrets.py` |
| `WEB_PUSH_VAPID_PRIVATE_KEY` | Path to VAPID private PEM | Written by the secret generator |
| `WEB_PUSH_VAPID_CLAIMS_EMAIL` | VAPID contact identity | `mailto:admin@example.com` |
| `EMAIL_BACKEND` | Django email backend | SMTP backend |
| `EMAIL_HOST`, `EMAIL_PORT` | SMTP host and port | Blank host; port `587` |
| `EMAIL_USE_TLS`, `EMAIL_USE_SSL` | SMTP transport mode | TLS true, SSL false; do not enable both |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | SMTP authentication | Local credentials only |
| `DEFAULT_FROM_EMAIL` | Sender identity | Defaults to `EMAIL_HOST_USER` |
| `EMAIL_TIMEOUT` | SMTP connection timeout | `20` seconds |
| `STATION_IDLE_EMAIL_ENABLED` | Enable station-idle escalation | `false` |
| `STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS` | Station email monitor cadence setting | `30` seconds |
| `STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS` ... `STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS` | Station escalation thresholds | `900`, `1800`, `2700`, `3600`; must be positive and strictly increasing |
| `PLC_DISCONNECTION_EMAIL_ENABLED` | Enable PLC communication alerts | `false` |
| `PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS` | Eligible shift time before a PLC alert | `1800` seconds |
| `PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS` | PLC email monitor cadence setting | `30` seconds |
| `CALIBRATION_PER_PIECE_EMAIL_ENABLED` | Enable daily line calibration-per-piece alerts | `false` |
| `CALIBRATION_PER_PIECE_EMAIL_THRESHOLD` | Trigger when total cycles ÷ PASS is greater than this value | `1.5` |

The email monitor's default polling interval is the smaller of the station-idle and PLC-disconnection monitor interval settings. `run_email_monitor --interval` or `runserver --email-monitor-interval` can override it for a run. Calibration-per-piece alerts use the same monitor loop; there is no separate calibration polling interval.

The calibration-per-piece settings are read by Django even though they are not currently listed in `.env.example`; add them to the private root `.env` when enabling that feature.

For PostgreSQL, set `DB_ENGINE=postgresql` and provide valid database credentials. Create the database before running migrations.

## PLC configuration

The application supports two bootstrap/configuration paths. After either path writes configuration, the database is the collector's runtime source of truth.

### Private JSON bootstrap

Create `config/plc_config.json` locally. The file is git-ignored because it can contain plant-specific IP addresses and tag details. Its schema is validated in `backend/core/services/plc_config.py`.

The top-level JSON object contains `schema_version` and a non-empty `plants` array. A plant contains `plant_id`, `plant_name` and `lines`; a line contains `line_id`, `line_name` and `stations`; a station contains `station_id`, `station_name`, `polling_interval_ms`, `reconnect_interval_ms`, `event_detection`, optional machine-state configuration and `plcs`; each PLC contains its `plc_id`, name, address, protocol, rack, slot and tags.

Event detection is configured at station level and includes:

- `trigger_tag`: the tag name used to detect production results.
- `active_values`: raw result values accepted as final result states.
- `rearm_value`: the raw idle value that must be observed before the next result can be accepted.
- `result_mapping`: maps active raw values to `PASS` or `FAIL`.
- `processing_value`: optional intermediate processing state; defaults to `3`.
- `result_polling_interval_ms`: result polling cadence; defaults to 200 ms and cannot be below 50 ms.

A normal bootstrap writes the hierarchy and PLC/tag records to the database. A dry run validates and performs the writes inside a rolled-back transaction:

```powershell
cd backend
python manage.py sync_plc_config --dry-run
python manage.py sync_plc_config
```

### PLC configuration through Excel

A Django superuser can use **Configuration → PLC Configuration** to download a workbook template, upload it, preview validation, and confirm the replacement.

The workbook must be an `.xlsx` file with a `PLC_Tags` worksheet. It must be 5 MB or smaller and contain no more than 5,000 data rows. Header matching is case-insensitive. Required columns are:

| Column | Meaning |
|---|---|
| `PLC_ID` | Stable PLC identifier within the station |
| `PLC_Name` | PLC display name |
| `PLC_IP` | PLC IPv4 address |
| `Protocol` | Currently `siemens_s7` |
| `Rack` / `Slot` | Siemens S7 connection settings |
| `Tag_Name` | Name of a PLC tag |
| `Address` | Siemens marker WORD address, such as `MW3008` |
| `Data_Type` | Currently signed `int16` |
| `Role` | `measurement`, `result`, or `machine_state` |

Optional columns:

| Column | Meaning |
|---|---|
| `Include_In_Failure_Analysis` | Boolean controlling whether a measurement tag participates in failure-reason analytics |
| `State_Mapping_JSON` | JSON object mapping raw values for that PLC tag to semantic labels such as `PASS` or `FAIL` |

Import validation also checks valid IPv4 addresses, supported protocol/data type, valid Siemens MW addresses, even MW byte offsets, unique tag names/addresses per PLC, exactly one result-role tag per PLC, and no more than one machine-state tag per PLC. Every PLC's result tag name must match the station's configured `event_detection.trigger_tag`.

**Preview is read-only.** Confirmation reparses and validates the workbook, then applies the replacement transactionally:

- PLCs represented in the workbook are created or updated and activated.
- Previously configured PLCs omitted from the workbook are deactivated.
- Existing active tag versions are deactivated and imported tag versions are inserted.
- Historical PLC and tag records are retained; they are not deleted.
- The station's physical production table is extended with columns for newly configured tags.
- Existing table columns and historical production rows are retained even when a tag is omitted.

See [docs/PLC_CONFIGURATION_UPLOAD.md](docs/PLC_CONFIGURATION_UPLOAD.md) for the workbook schema, replacement semantics, event-time mappings, and setup details.

### Dynamic configuration and no assumed tag addresses

PLC IP addresses, rack/slot values, trigger-tag names, measurement-tag names, and memory addresses are loaded from the configured database records. The backend does not choose a fixed PLC IP or assume that a specific test name/address exists. The event detector uses the configured trigger-tag name, and each PLC workbook supplies the site's actual tag names and memory addresses.

## Collector and production-event behavior

The collector uses the active PLC and tag configuration stored in the database. Supported adapter modes are `mock` and `siemens` (the PLC protocol is `siemens_s7`). The current code does not provide an active Modbus TCP adapter.

The collector is designed for read-only PLC polling. It reads each configured tag and updates the live PLC snapshot. Machine-state tags, when configured, are read by the station runner through the same PLC adapter and station worker; they do not require a second PLC connection.

### Result detection and re-arming

Each PLC has its own result detector. The expected sequence is configurable and normally follows:

1. The detector must first observe the configured re-arm/idle value.
2. It may observe an optional processing value.
3. It accepts a configured final result value and maps it to `PASS` or `FAIL`.
4. It returns to waiting-for-idle and will not accept another result until the re-arm value is observed again.

The processing value is optional for event detection. An idle → PASS/FAIL transition is still recorded if no processing value was observed, but its measured cycle time is `NULL`. A result already present when a collector starts is not counted until that PLC first reports its re-arm value. One PLC's detector/re-arm state is independent from another PLC at the same station.

### Live PLC snapshots and communication status

Each active PLC has one `PLCLiveSnapshot` row. The collector updates the latest tag values, last successful read, last attempted read, connection status and last error. A failed PLC read does not overwrite that PLC's last known good values. When a collector stops, its PLCs are marked disconnected.

The dashboard can report `CONNECTED`, `STALE`, `ERROR`, `DISCONNECTED`, or `UNKNOWN`. A snapshot reported as connected is surfaced as `STALE` when its successful-read age exceeds max(`LIVE_SNAPSHOT_STALE_SECONDS`, three times the station polling interval). A stale snapshot is not a fresh communication success.

### Cycle detection and persistence

For each accepted PASS/FAIL result the collector creates a unique event UUID and persists the event to:

1. the central Django `ProductionEvent` ledger; and
2. the corresponding station-specific physical production table.

The two writes use the same event UUID and are performed transactionally. Reprocessing an already stored UUID does not create a duplicate production cycle.

## Database and station production tables

The central Django database stores the plant hierarchy, PLC configuration, live snapshots, schedules, maintenance intervals, users, notifications, and production events.

Key models include:

| Model | Purpose |
|---|---|
| `Plant`, `ProductionLine`, `Station` | Plant → line → station hierarchy |
| `PLCDevice`, `PLCTag` | Active and historical PLC/tag configuration |
| `ProductionEvent` | Central PASS/FAIL event ledger, values, event-time mapping snapshot, cycle timing and hour buckets |
| `PLCLiveSnapshot` | Latest communication state and tag values for one PLC |
| `StationDataTable`, `StationDataColumn` | Registry mapping each station and configured tag to its physical table/column |
| `ProductionShift`, `ShiftBreak` | Line defaults or station-specific shifts and breaks |
| `MachineStateInterval` | Observed physical machine-state intervals per PLC |
| `StationMaintenanceInterval` | Recorded maintenance start/end intervals |
| `UserProfile`, `Role` | User hierarchy, role, manager and access assignments |
| `StationIdleEpisode`, `StationIdleEmailLog` | Station-idle email episode and per-recipient delivery state |
| `PLCConnectionEpisode`, `PLCConnectionEmailLog` | PLC outage episode and per-recipient delivery state |
| `LineCalibrationEmailLog` | Daily line calibration-per-piece email delivery state |

### One physical production table per station

Every station receives one `production_station_*` table containing one row per completed production cycle for that station.

The table name is generated from sanitized plant, line and station IDs and ends with the station database primary key, for example:

```text
production_station_bgliin_20_amp_manual_middle_testing_s1
```

The chosen name is registered in `StationDataTable` when the table is first created and is not renamed if a station is later renamed.

Common columns include `event_uuid`, `occurred_at`, `production_date`, `hour_bucket_start`, `hour_bucket_end`, `plc_id`, `production_result`, `cycle_start_at`, `cycle_time_seconds`, `received_at`, and `tag_values_json`. Each configured tag adds a nullable typed column named from both its PLC ID and tag name. Thus, identical tag names on different PLCs do not collide. The JSON field retains the complete reading.

Table synchronization is additive: new tags add columns; removed tags are marked inactive; old columns and their historical values are not dropped. Tables are created/extended automatically when stations are configured, a workbook is confirmed, the collector starts, or an event is persisted. The command `python manage.py sync_station_tables` can reconcile tables manually.

## Production dashboard

The authenticated **Overview** page supports all-plants, plant, production-line, and station scope. Filters cascade from plant to line to station. Date filters use the configured production reporting timezone. The page refreshes its dashboard data every four seconds while visible, does not overlap an outstanding refresh, cancels stale requests when filters change, and uses a 15-second request timeout. If refreshes stop succeeding, the page retains the last figures and marks the data as stale.

The Overview renders a dedicated comparison page for each hierarchy scope. **All plants** shows the configured plant list and plant-level production comparison only. Selecting a plant opens that plant's production-line comparison; selecting a line opens its station comparison; selecting a station opens the detailed station dashboard. Configured entities with no recorded output remain visible in their comparison. Comparison rows drill down one hierarchy level.

The station-level **View station charts** launcher includes the OEE parameter breakdown. It opens in the same chart modal as the other charts, not as a separate always-visible panel. Historical date views hide live Station Status because it describes current production activity, not historical state.

The Overview includes:

- Production total, PASS, FAIL and PASS rate.
- Average measured cycle time, together with the number of cycles that have a valid measured duration.
- Average Calibration Per Piece, calculated as total production cycles divided by PASS cycles. It is unavailable when there are no PASS cycles.
- Inputted ideal cycle time where the selected scope has a single station.
- OEE KPI with a visible Availability, Performance and Quality breakdown, including schedule/maintenance/idle/operating time, station-weighted ideal output time, and PASS/FAIL counts.
- Top Not OK reason and a failure-reason distribution.
- Hourly PASS/FAIL production.
- Hourly OEE with OEE, Availability, Performance, Quality, PASS and total counts.
- Hourly failures by classified test reason. This chart displays classified reason occurrences; it does not draw an "Unclassified" reason series.
- Cycle-time trend and station/PLC comparison.
- Monthly production by calendar day, including days with zero events.
- Live PLC connection/read information and recent production events.
- Physical machine-state utilization when machine-state signals are configured.
- Production-activity Station Status across stations and their PLCs.

The monthly production panel has its own month selector and is independent of the single-day filter used by the other charts. The monthly endpoint returns every calendar day in the selected month.

The Overview is not a PLC configuration console. PLC IP addresses, tag memory addresses and physical station table names are exposed only to superusers.

## Cycle time and ideal cycle time

### Measured cycle time

Measured cycle time is the duration between:

- the first successful poll that observes the configured processing state; and
- the poll that observes the final PASS/FAIL result.

The elapsed duration is measured using a monotonic clock. The timestamp of the processing observation is also retained. A valid measured duration is limited by the result polling cadence. The duration is stored as `NULL` when the processing state was not observed, a read failed, the PLC reconnected during the cycle, or the gap between result reads exceeded `CYCLE_TIME_MAX_POLL_GAP_FACTOR` times the result polling interval.

A PASS/FAIL event can therefore be counted even when its cycle-time measurement is unavailable. The dashboard's average cycle time uses only non-null measurements. No arbitrary measurement tag or memory address is interpreted as a cycle-time source.

### Ideal cycle time

Ideal cycle time is the expected processing duration for one unit on one PLC of a station. It is configured as a line default or as a station override:

- `cycle_time_mode=INHERIT` uses the production line's default ideal cycle time.
- `cycle_time_mode=CUSTOM` uses the station's own `ideal_cycle_time_seconds`.

The value is optional and is never invented by the application. It is configured in **Stations** / **Production schedule** or through the station configuration API. A valid ideal cycle time must be greater than zero.

The configured station ideal cycle time is the expected processing duration for one unit on one PLC. The station theoretical capacity is `(3600 ÷ ideal_cycle_time_seconds) × active PLC count` units per hour. Active PLC count is derived from the station's current active PLC configuration; adding or deactivating a PLC automatically updates capacity and OEE machine-time. Actual output can differ because of downtime, cycle variation, quality losses and the PLC process.

## Production schedule and Station Status

### Shifts, breaks and inheritance

Line schedule configuration contains the default ideal cycle time and enabled shifts. Each shift has a name, start time, end time, working days and enabled state, with optional enabled breaks. Times are interpreted in `PRODUCTION_REPORTING_TIMEZONE`.

A station independently chooses whether to inherit or override:

- ideal cycle time (`cycle_time_mode`); and
- shifts/breaks (`schedule_mode`).

Changing a line default immediately affects stations that inherit that setting. A station's custom cycle time and custom schedule can be selected independently. A shift ending at or before its start time continues into the next local day; its working day is the day on which the shift starts. Shift-overlap and schedule validations are enforced by the backend.

The **no-result idle timeout** is different from ideal cycle time. It is a station-specific value, entered in minutes. Leaving the timeout empty disables Station Status inactivity monitoring for that station. It is not inherited from the line.

### Station Status calculation

Station Status uses the most recent PASS/FAIL result across all active PLCs assigned to the station. It is a production-activity indicator; it does not read the physical machine-state signal.

The station's idle clock accumulates only eligible scheduled time after the latest result. Enabled shift breaks and recorded maintenance intervals are excluded. The clock pauses outside shifts and during breaks or maintenance.

| Status | Meaning |
|---|---|
| `LIVE` | A result exists and the configured eligible-time idle threshold has not yet been reached. |
| `IDLE` | The configured eligible-time idle threshold has been reached. |
| `OUTSIDE SHIFT` | Current time is outside an enabled shift; the clock is paused. |
| `ON BREAK` | Current time is within an enabled shift break; the clock is paused. |
| `MAINTENANCE` | A station maintenance interval is active; inactivity monitoring is paused. |
| `NO DATA` | No PASS/FAIL result has been recorded for the station. |
| `NOT CONFIGURED` | No positive station idle timeout or no enabled shift is configured. |

A new PASS/FAIL event resets the status clock. A disconnected PLC can cause a station to appear idle because results stop arriving; check PLC connection status separately before concluding that the production process itself has stopped.

### Maintenance

Maintenance intervals retain the entered start time and an optional end time. Maintenance is excluded from scheduled production time and pauses Station Status and station-idle email escalation. An authorized account can mark a station under maintenance, enter the actual maintenance start date/time, and optionally select a 15-, 30-, 45- or 60-minute duration. Omitting a duration creates an open interval that remains active until it is manually ended. A future start time and overlapping maintenance intervals are rejected. Once maintenance ends, a fresh idle episode can be evaluated if the station still has not produced a result.

## Overall Equipment Effectiveness (OEE)

The application calculates OEE per station using the station's effective ideal cycle time and effective shift schedule. It does not apply a single ideal cycle time across an entire plant or line.

For each station and reporting period:

- **Net scheduled time** = enabled shift time less enabled breaks and recorded maintenance.
- **Estimated idle time** = station-level production-result gaps beyond the 60-second result-gap grace, capped at net scheduled time.
- **Operating time** = aggregated net scheduled PLC-time − aggregated estimated PLC idle-time. Each active independent PLC contributes its own machine-seconds; the configured shift duration itself is not multiplied or extended.
- **Availability (%)** = operating time ÷ net scheduled time × 100.
- **Performance (%)** = ideal cycle time × total PASS/FAIL cycles ÷ operating time × 100.
- **Quality (%)** = PASS cycles ÷ total PASS/FAIL cycles × 100.
- **OEE (%)** = Availability × Performance × Quality ÷ 10,000.

The API returns net scheduled, estimated idle and operating time, plus production inputs with the OEE components. Hourly OEE uses the same station-level time model and reports estimated idle time in its hourly buckets. At line and plant scope, the backend combines additive station time and output inputs and recalculates the ratios; it does not take a simple average of station percentages. The dashboard treats the aggregate as unavailable if an active station is missing required inputs rather than silently excluding that station.

**Availability idle input:** OEE estimates idle duration independently for each PLC from gaps between consecutive production events on that PLC. The analytics service applies a 60-second result-gap grace by default, counts the part of each gap beyond that grace, and distributes it into reporting-hour buckets. PLC idle seconds are summed and capped at aggregated net scheduled PLC-time when Availability is calculated.

This OEE idle proxy is not the physical machine-state signal and is not the schedule-aware Station Status idle clock. It is an analytics estimate based on production events. It can differ from a physical sensor measurement. Performance is not capped by the backend and may exceed 100% when measured output is faster than the configured ideal. The Overview OEE KPI display clamps its displayed value to the 0–100% range.

For hourly OEE, completed historical hours use their full hour bounds. The current hour is evaluated using elapsed time and production results received up to the current instant. Future hours are unavailable. OEE is unavailable when required inputs are missing, including ideal cycle time, enabled shifts, positive net scheduled time or operating time.

## Physical machine state and utilization

Machine-state utilization is separate from Station Status and OEE event-gap idle estimation. It requires a physical PLC signal whose configured raw values represent machine running and stopped states.

### Configure a machine-state signal

1. In the PLC workbook, assign the relevant tag the `machine_state` role. A PLC can have at most one such tag.
2. In the station's **Production analytics** configuration, enter the raw `running_values` and `stopped_values` arrays.
3. Optionally set the machine-state idle-alert threshold. If it is not supplied, the system default `MACHINE_IDLE_ALERT_THRESHOLD_SECONDS` is used.

No machine-state tag name, address or raw state value is assumed by the application. Each PLC may use a different tag/address; the station mapping defines the values that mean running or stopped.

When a machine-state tag or mapping is absent, machine-state metrics are unavailable rather than silently displayed as zero. A raw value that does not match either configured set, a failed read, or a disconnected PLC is treated as `UNKNOWN`.

### State recording and aggregation

The collector records a `MachineStateInterval` when the observed state changes. An open interval is extended with a last-observed heartbeat. Time is counted only through the last successful observation; time after a stopped collector or failed communication is unknown, not presumed to be running or idle. A stale heartbeat closes the previous interval at its last observation.

The dashboard aggregates machine-seconds across configured PLCs. PLCs are independent machines/testers, so their elapsed times are added rather than merged. Running, idle and unknown intervals are split at reporting-hour boundaries.

| Metric | Meaning |
|---|---|
| Running time | Observed time mapped to a configured running value |
| Idle time | Observed time mapped to a configured stopped value |
| Unknown time | No reliable machine-state observation |
| Monitored time | Running + idle time |
| Machine utilization | Running ÷ monitored × 100 |
| Idle percentage | Idle ÷ monitored × 100 |

Machine idle alerts use the station's configured machine-state threshold (default 15 minutes). They are in-page Overview notifications and are deduplicated by idle episode; they are not browser push or email alerts.

## Failure-reason classification

Failure-reason analytics are data-driven. Tag names, PLC addresses and raw values are not embedded in the analytics algorithm.

### Configuration

Use optional `State_Mapping_JSON` for per-tag raw-value mappings in the Excel workbook. For example:

```json
{"0":"PASS","1":"Open Circuit","2":"FAIL"}
```

The example is illustrative; the raw values and labels must match the PLC program and the configured test semantics. `Include_In_Failure_Analysis` controls whether a measurement tag participates in reason classification. A tag with the `result` role is the master production result for that PLC; each PLC must have exactly one result tag.

A station may also configure the station-level `event_detection_config.measurement_result_mapping`, which maps measurement tag raw values to semantic outcomes. The station-level measurement mapping is used for included measurement tags when present; otherwise the event's per-tag mapping is used. The result tag uses its own tag-level mapping when it has one, otherwise the configured `event_detection_config.result_mapping`.

### Classification rules used by the current code

For each failed production event:

1. The event's immutable `failure_tag_config_snapshot` is read. It records the emitting PLC's active result/measurement tag configuration at event time, including the include flag, per-tag mapping and station-level measurement mapping.
2. Exactly one result-role tag must be present in that snapshot.
3. The raw value recorded for the result tag must exist and map to the text `FAIL` (case-insensitive). Otherwise no measurement reasons are returned.
4. Only measurement tags with `Include_In_Failure_Analysis=true` are evaluated.
5. A measurement is counted as a failure reason only when its configured mapping resolves its raw event value to the text `FAIL` (case-insensitive).

Therefore, a raw result value such as `2` is not intrinsically special in the analytics code. It is classified according to the configured mapping for that PLC's result tag. Likewise, measurement value `2` contributes a reason only if the applicable measurement mapping labels it `FAIL` and the tag is included. A failed master result does not automatically mark every measurement tag as failed.

The failure-reason pie uses failed test occurrences as its percentage basis. One product can contribute multiple failed test occurrences when multiple included measurement tags map to `FAIL`. Events without a classifiable test reason remain counted as unclassified in backend summary metadata; the hourly failure chart displays classified reasons only and does not add an Unclassified series.

### Historical events

The active tag configuration is snapshotted when a new event is persisted. Later workbook imports do not rewrite the snapshot on older events and therefore do not silently reclassify history. Events created before event-time snapshot fields or before station-level mapping metadata existed may remain unclassified or use their older captured per-tag mapping format. The application does not infer missing historical tag state from today's configuration.

Diagnose recent unclassified records with:

```powershell
cd backend
python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING --limit 100
```

Use the station's configured `station_id`, not its database primary key. The diagnostic is read-only. Also check the configured result-role tag, event snapshot contents, measurement include flags, and raw values against the actual PLC program. The separate `monitor_cycle_signals` troubleshooting command has a diagnostic-only optional lookup for an MW438 start-time signal (or tag names `start_time`/`start_time_mw438`); this lookup does not drive normal collector event detection or failure classification.

## Automated email notifications

Email monitoring is driven by the Django management command `run_email_monitor`. The custom `runserver` command automatically launches it as a child process whenever at least one of the three email feature flags is enabled. The email monitor is independent of the browser and continues while Angular is closed.

### Automatic startup and manual control

From the `backend` directory:

```powershell
python manage.py runserver 127.0.0.1:8000
```

Automatic email monitoring starts only when one or more of these are true:

- `STATION_IDLE_EMAIL_ENABLED`
- `PLC_DISCONNECTION_EMAIL_ENABLED`
- `CALIBRATION_PER_PIECE_EMAIL_ENABLED`

To suppress the monitor for one server run:

```powershell
python manage.py runserver 127.0.0.1:8000 --no-email-monitor
```

To override its polling interval for that run:

```powershell
python manage.py runserver 127.0.0.1:8000 --email-monitor-interval 15
```

The monitor can also run as a standalone process:

```powershell
python manage.py run_email_monitor
python manage.py run_email_monitor --once
python manage.py run_email_monitor --interval 15
```

Do not run a standalone monitor at the same time as the monitor auto-started by `runserver`. The command has a local process lock to prevent a second copy for the same checkout on the same computer; this local lock is not a distributed lock for multiple machines sharing one database.

### SMTP configuration

The backend uses Django's email backend. Configure the root `.env` with an SMTP host and sender address before enabling email features. Example Gmail STARTTLS configuration:

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
EMAIL_HOST_USER=your-account@example.com
EMAIL_HOST_PASSWORD=your-provider-approved-app-password
DEFAULT_FROM_EMAIL=IIoT Alerts <your-account@example.com>
EMAIL_TIMEOUT=20
```

Use an approved App Password or organizational SMTP relay. Do not use a normal Google account password unless the provider explicitly supports it. When using implicit SSL on port 465, set `EMAIL_USE_TLS=false` and `EMAIL_USE_SSL=true`. Django settings reject a configuration with both TLS and SSL enabled.

All email feature flags default to false. Keep them disabled until the SMTP connection and all recipient emails have been tested. With the SMTP backend selected, enabling any email feature while `EMAIL_HOST` or `DEFAULT_FROM_EMAIL` is missing causes Django settings initialization to fail.

### Station-idle escalation

Station-idle monitoring uses the schedule-aware Station Status evaluation. The station needs a positive, station-specific no-result timeout and an enabled effective shift schedule. The first idle episode begins when the configured eligible-time no-result timeout is reached after the latest PASS/FAIL result.

Once the station is IDLE, email escalation uses its own eligible-idle thresholds, which default to:

| Eligible time in the confirmed idle episode | Recipients |
|---:|---|
| 15 minutes | Assigned Line Head and relevant Maintenance users |
| 30 minutes | Relevant HOD / Manager |
| 45 minutes | Relevant Production Head |
| 60 minutes | Relevant Plant Head |

Thresholds are configurable with `STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS` through `STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS`; they must be positive and strictly increasing. The thresholds are separate from the station's `idle_timeout_minutes`, and they do not change ideal cycle time.

Escalation time accumulates during enabled shifts, excludes enabled breaks and active maintenance, and pauses outside shifts. A new PASS/FAIL result ends the episode. A maintenance interval closes the current email episode; a later idle episode can begin after maintenance if no new result has arrived.

Each recipient and escalation level has a durable delivery record. Successful messages are not repeated on every poll. Failed delivery is retried with bounded exponential backoff (1, 2, 4, 8, 16, 32, then 60 minutes). Recipients must be active users with valid email addresses and the relevant role/resource scope.

### PLC disconnection alerts

Each active PLC is evaluated independently using its `PLCLiveSnapshot` connection status and last-successful-read time. No production result is not, by itself, proof of a PLC disconnection. A missing snapshot or `UNKNOWN` communication status is not used to start an alert episode.

The default alert threshold is 1,800 eligible shift seconds (30 minutes), configurable with `PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS`. The timer accumulates across enabled shifts and excludes enabled shift breaks. It is persisted so a monitor restart does not reset the accumulated outage time. A fresh connected snapshot closes the outage episode; a later outage starts a new episode.

PLC disconnection email recipients are active Django Super Users with valid email addresses. A Super User must have an email address configured. At least one enabled shift schedule is required for eligible outage time to accumulate. The PLC outage timer does not use the station's ideal cycle time or its station-idle timeout.

### Calibration-per-piece alerts

The monitor also checks a daily metric for each active production line:

```text
Avg. Calibration Per Piece = Total production cycles / PASS cycles
```

When the value is strictly greater than `CALIBRATION_PER_PIECE_EMAIL_THRESHOLD` (default `1.5`), the system sends an alert to active Line Head users assigned to that line. The production date is based on `PRODUCTION_REPORTING_TIMEZONE`. No alert is sent before the line has at least one PASS event. Each line/production-date/recipient has a persistent delivery record, and failed messages use the same retry/backoff service.

Enable with the following optional local `.env` values:

```dotenv
CALIBRATION_PER_PIECE_EMAIL_ENABLED=true
CALIBRATION_PER_PIECE_EMAIL_THRESHOLD=1.5
```

These calibration emails are persisted in `LineCalibrationEmailLog`. The current Email Notification History API/UI lists station-idle and PLC-disconnection delivery logs; it does not currently include calibration-per-piece log rows.

### Notification history and diagnostics

Authenticated users can read:

`GET /api/v1/notifications/email/history/`

The default limit is 100 and the maximum is 200. Super Users can see recipient addresses and full delivery errors. Other authenticated users see only records in their assigned line scope; recipient addresses are hidden and delivery errors are reduced to a generic failure message.

Use Django's in-memory email backend for automated tests. A passing test does not validate external SMTP authentication or delivery. See [backend/docs/email-monitor.md](backend/docs/email-monitor.md) and [commands.md](commands.md) for the full operational steps.

## Browser push notifications

Browser push is a separate notification channel for schedule-aware Station Status. It is not email and is not the physical machine-state alert.

1. Generate and retain the VAPID keys using `python scripts/generate_secrets.py` from the repository root.
2. Apply backend migrations with `python manage.py migrate`.
3. Start Django with the generated VAPID settings loaded.
4. Start the dispatcher from `backend` in a separate terminal:

```powershell
python manage.py send_station_status_push
```

The dispatcher checks every five seconds by default. It sends the first push when Station Status becomes IDLE and repeats every 120 eligible scheduled seconds during that episode. A new PASS/FAIL result resets the episode. The dispatcher persists its notification checkpoint and is independent of the email monitor.

5. Sign in to Angular from localhost or HTTPS, select **Enable push notifications** on the Overview page, and grant browser permission.

Push requires a supported browser, Service Worker, Push API, allowed notification permission, valid VAPID keys, and access to the browser's push service. Run only one dispatcher process per database. Use `python manage.py send_station_status_push --once` for one diagnostic pass.

## Authentication and role permissions

The Angular application uses Django session authentication. CSRF protection applies to state-changing requests. The Django API enforces authorization; hiding a frontend control is not a security boundary.

A signed-in non-superuser needs a `UserProfile`, a valid role and an appropriate plant/line assignment to access protected operational data. Super Users bypass the normal role scope and have full administrative access.

### Roles and data scope

| Role | Dashboard scope | User creation | Schedule editing | Maintenance editing |
|---|---|---|---|---|
| **Super User** | All active plants, lines and stations | Can create/manage all application roles and administer any account | Yes | Yes |
| **Plant Head** | Assigned plant(s), including active lines and stations in those plants | Can create application roles beneath their account | Yes | Yes |
| **Production Head** | Assigned plant(s), including active lines and stations in those plants | Can create roles other than Plant Head and Super User | Yes | Yes |
| **HOD / Manager** | Assigned plant scope; inherits all active lines in those plants | Can create Line Head and Maintenance users | Yes | Yes |
| **Line Head** | Explicitly assigned production lines and their stations | No | No | No |
| **Maintenance** | Explicitly assigned production lines and their stations | No | No | Yes |

Plant Head and Production Head assignments use plant IDs. HOD / Manager receives the active line scope inherited from the creator's plant access and does not need individual line IDs. Line Head and Maintenance use explicitly assigned line IDs.

The reporting manager is recorded when an account is created. Non-superusers can update basic details and active state only for users directly created under them. Only a Super User can change a user's role or scope. Only a Super User can permanently delete an account. Accounts with subordinate users cannot have their role/scope changed or be deleted until their reporting structure has been reassigned.

The following permission distinctions are enforced in the backend:

- PLC hierarchy configuration, PLC/tag administration, and workbook import are Super User-only.
- Plant Head, Production Head and HOD / Manager can edit production schedules.
- Plant Head, Production Head, HOD / Manager and Maintenance can start/end station maintenance.
- Line Head and Maintenance can view their assigned station/line operational data; Line Head cannot edit schedules or maintenance.
- A user without a profile or assigned scope is denied scoped dashboard and operational access.

### Account fields and passwords

User management stores first name, surname, email/login ID, WhatsApp number, role, reporting manager and assigned scope. The WhatsApp field is stored as contact information only.

When an account is created, the backend generates an initial password and returns it once to the creating manager. Share it securely; the user can change it after signing in. Users can change their own password through **Settings**. Super Users can reset any account password; a manager can reset passwords for accounts in their reporting subtree.

## API reference

The application API is mounted under `/api/v1/`. Protected endpoints require an authenticated session (or configured HTTP Basic authentication); state-changing session requests require CSRF protection. Scope parameters are database primary keys, not the plant/line/station business codes.

### Authentication and users

| Endpoint | Purpose |
|---|---|
| `GET /auth/csrf/` | Obtain CSRF cookie/token |
| `GET /auth/me/` | Current authenticated user and permissions |
| `POST /auth/login/` | Create a session |
| `POST /auth/logout/` | End the session |
| `POST /auth/password/change/` | Change the current user's password |
| `GET /users/` | List users the caller is permitted to manage and available role/scope options |
| `POST /users/` | Create an allowed subordinate account |
| `PATCH /users/<user_id>/` | Update permitted account details; role/scope changes are Super User-only |
| `DELETE /users/<user_id>/` | Permanently delete a user; Super User-only |
| `POST /users/<user_id>/password/` | Reset a managed user's password |

### Dashboard

Dashboard endpoints accept `plant_id`, `line_id`, and/or `station_id` as database IDs. The selected identifiers must form a consistent hierarchy. Date filters use `YYYY-MM-DD` in `PRODUCTION_REPORTING_TIMEZONE`; omitted dates default to today where a date is required. The inclusive date range is limited by `DASHBOARD_MAX_RANGE_DAYS`.

| Endpoint | Purpose |
|---|---|
| `GET /dashboard/hierarchy/` | Active plant → line → station hierarchy, cycle-time information and PLC counts |
| `GET /dashboard/summary/` | Production totals, PASS/FAIL, cycle-time metrics, failure analysis, station OEE, connectivity, collector status and hierarchy breakdown |
| `GET /dashboard/hourly/` | Zero-filled reporting-hour production, average measured cycle time, hourly OEE and hourly failure-reason occurrences |
| `GET /dashboard/monthly-production/` | Daily production/PASS/FAIL totals for `month=YYYY-MM` and the selected scope |
| `GET /dashboard/station-live/` | Active PLC snapshots, effective connection status, last read and latest values |
| `GET /dashboard/recent-events/` | Recent production events and tag-value details |
| `GET /dashboard/machine-utilization/` | Physical machine-state running/idle/unknown time, utilization, hourly aggregation and machine idle alerts |
| `GET /dashboard/production-inactivity/` | Schedule-aware Station Status, last result, eligible idle time, threshold, schedule state and next due notification |
| `GET /dashboard/station-maintenance/` | Read or update maintenance state for stations inside the caller's permitted scope |

### Configuration and notifications

| Endpoint | Purpose / access |
|---|---|
| `GET /config/plants/`, `GET /config/lines/`, `GET /config/stations/` | Read accessible hierarchy |
| `POST /config/plants/`, `POST /config/lines/`, `POST /config/stations/` | Configuration writes; Super User-only |
| `GET /config/stations/<station_id>/` / `PATCH /config/stations/<station_id>/` | Station configuration, including ideal cycle time and machine-state mapping; Super User-only |
| `GET /config/stations/<station_id>/plcs/` | PLCs and active tags for a station; configuration access is Super User-only |
| `GET /config/plc-import/template/` | Download Excel template; Super User-only |
| `POST /config/plc-import/preview/` | Validate workbook without committing changes; Super User-only |
| `POST /config/plc-import/confirm/` | Apply validated workbook replacement; Super User-only |
| `GET` / `PUT /config/lines/<line_id>/production-schedule/` | Read/update line ideal-cycle-time default and shifts; writes limited to schedule editors |
| `GET` / `PUT /config/stations/<station_id>/production-schedule/` | Read/update station inherit/custom modes, station idle timeout and custom shifts; writes limited to schedule editors |
| `GET /notifications/email/history/` | Read scoped email delivery history |
| `GET /notifications/push/public-key/` | Retrieve VAPID public key for signed-in browsers |
| `POST` / `DELETE /notifications/push/subscription/` | Register/remove the current user's browser subscription |

## Upgrade and validation

For an existing checkout, first fetch and fast-forward the branch you intend to run. Do not overwrite the local `.env` or private PLC configuration.

```powershell
git fetch origin
git switch feature/oee-net-scheduled-operating-time-2026-12-28
git pull --ff-only origin feature/oee-net-scheduled-operating-time-2026-12-28

cd backend
..\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py sync_station_tables
python manage.py check
python manage.py makemigrations --check --dry-run
```

Run the full backend test suite from `backend`:

```powershell
python manage.py test
```

Run frontend tests and build from `frontend`:

```powershell
npm ci
npm test -- --watch=false
npm run build
```

Useful focused backend suites include:

- `collector.tests.test_station_runner`
- `collector.tests.test_event_persistence`
- `core.tests.test_dashboard_api`
- `core.tests.test_email_notifications`
- `core.tests.test_failure_analysis`
- `core.tests.test_plc_excel`
- `core.tests.test_production_schedule`
- `core.tests.test_station_status`
- `core.tests.test_user_hierarchy_permissions`

A passing automated suite validates the tested code paths with test databases, mock PLC adapters and fake SMTP. It does not verify production SMTP credentials, plant network reachability, hardware behavior, backup/restore, or production deployment capacity.

## Troubleshooting

### Django says the secret key is missing or insecure

Run `python scripts/generate_secrets.py` from the repository root and confirm it updated the root `.env`. Do not commit that file.

### Frontend cannot reach Django or login/CSRF fails

- Confirm Django is listening on `127.0.0.1:8000`.
- Use the same host spelling on both sides: `localhost` with `localhost`, or `127.0.0.1` with `127.0.0.1`. Browser cookies are host-specific.
- Add the exact Angular origin to both `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS`.
- Restart Django after changing `.env`.
- Confirm that the user is authenticated and has a profile/scope that permits the requested page.

### PLCs are not being collected

- Confirm `COLLECTION_ENABLED=true`.
- Confirm the selected `PLC_MODE` is `mock` or `siemens`.
- Confirm there are active stations, PLCs and tags in the database.
- Confirm each PLC has the configured result tag and that its name matches `event_detection.trigger_tag`.
- Start with `PLC_MODE=mock` before testing physical communication.
- Inspect the Django console for station runner/adapter errors.

### No production events are recorded

- Confirm the collector has observed the configured re-arm value after it started.
- Confirm the actual raw result values are included in `active_values` and map to `PASS` / `FAIL`.
- The optional processing state is not required to count a result, but it is required to measure cycle time.
- The detector must observe the re-arm value again between two completed results.
- Check the latest PLC values in the station live view and verify the correct trigger tag/address.

### Failure reasons are Unclassified

- Confirm the event's master result tag maps the raw event value to `FAIL`.
- Confirm each relevant measurement tag is included in failure analysis.
- Confirm the station-level measurement mapping or that tag's own mapping labels the observed raw value as `FAIL`.
- Review the event-time snapshot; today's PLC configuration does not rewrite historical event snapshots.
- Run `diagnose_unclassified_failures` for recent records.

### Email monitor does not start

- Check that at least one intended email feature flag is true.
- For the default SMTP backend, confirm `EMAIL_HOST` and `DEFAULT_FROM_EMAIL` are non-empty.
- Confirm `.env` is the root-level file and restart Django after changes.
- Do not run `run_email_monitor` manually if the custom `runserver` already started it.
- For a one-off server run without automatic monitoring, use `--no-email-monitor`.

### Email is not delivered

- Check monitor output and `StationIdleEmailLog`, `PLCConnectionEmailLog` or `LineCalibrationEmailLog` for attempt state/error.
- Check recipient active status, role, line/plant assignment and email address.
- Confirm the station has a usable shift schedule for station-idle/PLC outage accumulation.
- For station escalation, confirm the station-specific no-result timeout and email escalation thresholds separately.
- A TCP connection test to the SMTP port proves reachability only; it does not prove TLS negotiation, SMTP authentication or message delivery.
- Use the provider-approved App Password or organizational relay.
- See [backend/docs/email-monitor.md](backend/docs/email-monitor.md).

### Browser push is not delivered

- Confirm the user is signed in and browser permission is granted for the correct origin.
- Use localhost for local development or HTTPS for deployment.
- Confirm VAPID public/private key values and private PEM path.
- Confirm `/sw.js` is served by Angular.
- Keep `send_station_status_push` running in one process per database.
- Inspect the push public-key and subscription API responses for 401/403/503 errors.

## Security and deployment notes

- Never commit `.env`, `backend/vapid_private.pem`, `config/plc_config.json`, real PLC IP addresses, passwords, SMTP credentials, collector tokens or other secrets.
- Keep PLC communication read-only wherever supported. Validate tag addresses, data types, event mappings and rack/slot settings against the actual PLC program.
- Do not expose Django's development server to the public internet.
- Use HTTPS, production-grade Django settings, restricted network access, database backups, logging, monitoring and a tested restore procedure before production deployment.
- The collector and email monitor are integrated into Django's custom development `runserver` process for local use. For production, run collector and email monitoring as separately supervised services rather than coupling them to web-worker lifecycles.
- Run only one collector owner and one email monitor per shared database unless a deliberate distributed coordination design has been implemented. The email monitor's current lock is local to a checkout/computer.
- The browser push dispatcher is also a separate process and must be supervised.
- Review user scopes and permissions before enabling operational accounts.

## Repository

- **Repository:** https://github.com/avviiiral/Live-PLC-Dashboard
- **Documentation branch:** `feature/oee-net-scheduled-operating-time-2026-12-28`
- **Default integration branch:** `main`

---

Built for configurable, locally controlled industrial production monitoring.
