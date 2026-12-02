# Live PLC Dashboard — IIoT 4.0

A configurable Industrial IoT platform for monitoring PLC-connected production stations, collecting machine data, and recording PASS/FAIL production events.

The repository currently contains a Django REST backend, an Angular dashboard, and a database-backed PLC collector runtime. The application is designed for local/on-premises operation: the database can remain on the factory or development machine, and PLC connection details are kept in private local configuration rather than committed to Git.

> **Implementation status:** The current implementation includes hierarchy configuration, session-based authentication, PLC Excel configuration import, Siemens S7 and mock adapters, production-event detection/persistence, and collector runtime controls. Physical PLC operation and production deployment still require site-specific network, hardware, security, and load validation.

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
- [Authentication and access](#authentication-and-access)
- [Tests and build checks](#tests-and-build-checks)
- [Troubleshooting](#troubleshooting)
- [Security notes](#security-notes)

## Architecture

```mermaid
flowchart LR
    PLC[Siemens S7 PLCs]
    Collector[Collector runtime]
    DB[(SQLite / PostgreSQL)]
    API[Django + DRF]
    UI[Angular dashboard]

    PLC <-->|Read-only polling| Collector
    Collector -->|Persist production events| DB
    API <--> DB
    UI <-->|REST / session + CSRF| API
```

- **Frontend:** Angular application served independently during development.
- **Backend:** Django and Django REST Framework provide authentication, configuration APIs, persistence, and application services.
- **Collector:** Collector threads are managed by the custom Django `runserver` command when collection is enabled. The collector loads active PLC and tag configuration from the database.
- **Database:** SQLite is the default local database. PostgreSQL is supported through Django's database configuration.
- **Configuration:** `config/plc_config.json` is a private bootstrap input. After bootstrap, the database is the runtime source of truth for collector configuration.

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
│   │   ├── services/          # Polling, event detection, persistence, runtime
│   │   └── tests/
│   ├── core/
│   │   ├── api/               # Authentication and configuration endpoints
│   │   ├── management/        # runserver and sync_plc_config commands
│   │   ├── migrations/
│   │   ├── services/          # PLC config and Excel import services
│   │   └── tests/
│   ├── project_config/        # Django settings, ASGI, URL configuration
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── src/app/
│   │   ├── pages/             # Login, overview, configuration
│   │   └── services/
│   ├── package.json
│   └── angular.json
├── config/
│   └── plc_config.json        # Create locally; intentionally git-ignored
├── docs/
│   └── PLC_CONFIGURATION_UPLOAD.md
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
git switch feature/json-driven-iiot-architecture
```

If you already have the repository cloned, update the branch:

```powershell
git switch feature/json-driven-iiot-architecture
git pull origin feature/json-driven-iiot-architecture
```

### 2. Create the root environment file

Run from the repository root:

```powershell
Copy-Item .env.example .env
```

Generate a strong Django secret key:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Put the generated value into `DJANGO_SECRET_KEY` in the root `.env` file. Do not commit `.env`.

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
python manage.py createsuperuser
python manage.py check
```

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
| `COLLECTION_ENABLED` | Start collector threads with custom runserver | `false` by default |
| `PLC_MODE` | Adapter mode: `mock` or `siemens` | `mock` |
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

Supported configuration values currently include Siemens S7 (`siemens_s7`), signed 16-bit integer tags (`int16`), and `measurement` / `result` tag roles. Each PLC must include the station's configured trigger tag.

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
| `Role` | `measurement` or `result` |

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

The current implementation uses normalized relational entities rather than creating a physical database table for every station:

- Plant
- ProductionLine
- Station
- PLCDevice
- PLCTag
- ProductionEvent
- Role and UserProfile

Production events reference their plant, line, station, and PLC. Tag values are stored with the event as structured JSON. This keeps the database schema manageable as stations and PLCs are added. A station-oriented reporting view can present tag values in a spreadsheet-like layout without creating a separate SQL table for each station.

SQLite is suitable for local development. PostgreSQL is available for deployments requiring a server database. Database backups and retention policies must be established for production use.

## Authentication and access

- Angular uses Django session authentication.
- CSRF protection is enabled for state-changing requests.
- The API uses Django authentication and enforces superuser permissions for hierarchy and PLC configuration operations.
- A Django superuser is required for the configuration console.

The data model defines role codes for Plant Head, Production Head, Line Head, and Maintenance. Verify and complete the corresponding application-level authorization workflows before assigning real users operational access; the presence of role records alone should not be treated as proof that every business permission is fully implemented.

## Tests and build checks

Run backend tests from the `backend` directory:

```powershell
python manage.py check
python manage.py test
```

Run frontend checks from the `frontend` directory:

```powershell
npm install
npm test
npm run build
```

The backend test suite covers API behavior, PLC Excel validation/replacement, collector event detection, persistence/retry behavior, adapters, and runtime controls. A passing automated test suite does not replace hardware-in-the-loop testing or production security review.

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

## Security notes

- Never commit `.env`, `config/plc_config.json`, real PLC IPs, passwords, collector tokens, or other secrets.
- Use a unique strong `DJANGO_SECRET_KEY`.
- Do not expose Django's development server to the public internet.
- Use HTTPS, hardened Django settings, restricted network access, backups, and a production-grade server before deployment.
- Restrict PLC network access to authorized collector hosts and use read-only communication wherever supported.
- Review user roles and API permissions before enabling production operations.

## Repository

- **Repository:** https://github.com/avviiiral/Live-PLC-Dashboard
- **Active development branch:** `feature/json-driven-iiot-architecture`

---

Built for configurable, reliable, and locally controlled industrial production monitoring.
