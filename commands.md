# Commands Reference

Commands are written for Windows PowerShell. Run each command from the directory shown immediately above it. Replace example IDs and station identifiers with values from your database.

## Git and branch

Run from the repository directory:

| Command | What it does |
|---|---|
| `git clone https://github.com/avviiiral/Live-PLC-Dashboard.git` | Clones the repository. |
| `git switch main` | Switches to the main integration branch. |
| `git pull --ff-only origin main` | Fast-forwards the local main branch from origin without creating a merge commit. |
| `git status --short --branch` | Shows the current branch and working-tree changes. |
| `git branch --show-current` | Prints the current branch name. |
| `git fetch origin` | Downloads remote branch and commit information without changing the working tree. |
| `git log -5 --oneline` | Shows the five latest commits. |
| `git diff --check` | Checks the current diff for whitespace errors. |

## Check installed versions

Run from any PowerShell directory:

| Command | What it does |
|---|---|
| `py -0p` | Lists Python versions registered with the Windows Python launcher and their paths. |
| `python --version` | Shows the Python version selected by `python` on PATH. |
| `py --version` | Shows the Python launcher version. |
| `python -m pip --version` | Shows pip's version and the Python installation it belongs to. |
| `node --version` | Shows the installed Node.js version. |
| `npm --version` | Shows the installed npm version. |

Run from the repository directory to inspect backend and frontend dependencies:

| Command | What it does |
|---|---|
| `python -m pip show Django djangorestframework django-cors-headers python-dotenv python-snap7 psycopg openpyxl pywebpush` | Shows installed versions and metadata for the main Python dependencies in the active Python environment. |
| `npm list --depth=0` | Lists the frontend's installed top-level npm packages and versions. |
| `npm ls @angular/core @angular/cli typescript rxjs vitest` | Shows the installed versions of Angular, TypeScript, RxJS and Vitest packages. |

## Create the local environment

Run from the repository directory:

| Command | What it does |
|---|---|
| `py -3.12 -m venv .venv` | Creates a virtual environment using Python 3.12. Use an installed Python version that satisfies the project's Python requirement. |
| `.\\.venv\\Scripts\\Activate.ps1` | Activates the virtual environment in PowerShell. |
| `deactivate` | Leaves the active Python virtual environment. |
| `if (-not (Test-Path .env)) { Copy-Item .env.example .env }` | Creates the root `.env` from the example without overwriting an existing local environment file. |
| `python -m pip install --upgrade pip` | Updates pip in the active virtual environment. |
| `pip install -r backend\\requirements.txt` | Installs the backend dependencies listed in the repository. |
| `python scripts/generate_secrets.py` | Generates the Django secret and Web Push VAPID key pair, updates the root `.env`, and writes `backend/vapid_private.pem`. Run from the repository directory. |

Keep `.env`, `backend/vapid_private.pem`, and private PLC configuration out of Git. Do not regenerate VAPID keys after browsers subscribe unless those browsers can subscribe again.

## Backend — Django

First run `cd backend` from the repository directory. Run the remaining commands in this section from `backend`:

| Command | What it does |
|---|---|
| `cd backend` | Moves into the Django project directory from the repository root. |
| `python manage.py check` | Runs Django's system checks. |
| `python manage.py makemigrations --check --dry-run` | Checks whether model changes need migrations without creating migration files. |
| `python manage.py showmigrations` | Lists migrations and shows which ones are applied. |
| `python manage.py migrate` | Applies all pending database migrations. |
| `python manage.py createsuperuser` | Creates the initial Django administrator account. |
| `python manage.py runserver 127.0.0.1:8000` | Starts Django on port 8000. The custom command starts the in-process PLC collector only when `COLLECTION_ENABLED=true`. |
| `python manage.py test` | Runs the complete backend test suite, including dashboard analytics and OEE tests. |
| `python manage.py test collector.tests.test_station_runner` | Runs the collector station-runner tests only. |
| `python manage.py test core.tests.test_station_status` | Runs the station-status API/service tests only. |
| `python manage.py test core.tests.test_dashboard_api` | Runs dashboard API tests, including station-level OEE calculation coverage. |
| `python manage.py test core.tests.test_user_hierarchy_permissions` | Runs the user hierarchy and access-control tests only. |
| `python manage.py test core.tests.test_failure_analysis` | Runs per-PLC tag-mapping and failure analytics tests. |
| `python manage.py test core.tests.test_plc_excel` | Runs PLC Excel import validation and state-mapping tests. |
| `python manage.py test collector.tests.test_event_persistence` | Runs production-event persistence and configuration-snapshot tests. |
| `python manage.py shell` | Opens the Django interactive Python shell with project settings loaded. |

## PLC configuration and station tables

Run from the `backend` directory:

| Command | What it does |
|---|---|
| `python manage.py sync_plc_config --dry-run` | Validates and simulates importing the private `config/plc_config.json` hierarchy and PLC configuration; database changes are rolled back. |
| `python manage.py sync_plc_config` | Imports the private JSON hierarchy and PLC configuration into the database. |
| `python manage.py sync_station_tables` | Creates or extends physical production tables for active stations. It is safe to run again. |
| `python manage.py sync_station_tables --station-id 1` | Synchronizes the physical production table for the station with database primary key `1` only. |
| `python manage.py sync_station_tables --include-inactive` | Also synchronizes tables for inactive stations. It does not delete tables. |
| `python manage.py sync_station_tables --backfill` | Copies existing central production-event ledger rows into station tables; duplicate events are skipped. |
| `python manage.py sync_station_tables --station-id 1 --backfill` | Synchronizes and backfills one station's table. |
| `python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING --limit 100` | Read-only diagnostic of recent failed events against the configured per-PLC-tag state mappings. The station ID is its configured identifier, not its database primary key. |

## Station status browser-push dispatcher

Run from the `backend` directory in a separate terminal from Django:

| Command | What it does |
|---|---|
| `python manage.py send_station_status_push` | Continuously checks for due station IDLE browser push notifications every 5 seconds by default. |
| `python manage.py send_station_status_push --interval 10` | Runs the dispatcher with a 10-second check interval. The minimum accepted interval is 1 second. |
| `python manage.py send_station_status_push --once` | Performs one dispatch pass and exits. |

Run only one dispatcher process per database. The dispatcher is separate from the Django web server and from the PLC collector.

## PLC signal diagnostic

Run from the `backend` directory, only when diagnosing a configured physical Siemens S7 station:

| Command | What it does |
|---|---|
| `python manage.py monitor_cycle_signals --station-id MIDDLE-TESTING` | Reads configured PLC result signals for the selected station for 5 minutes using the default 0.2-second interval. |
| `python manage.py monitor_cycle_signals --station-id MIDDLE-TESTING --duration 300 --interval 0.2` | Reads configured PLC result signals for 300 seconds at 0.2-second intervals. |

This diagnostic reads PLC memory only; it does not write to the PLC. Stop the normal collector first to avoid opening duplicate Siemens sessions. PLC IPs, rack/slot values and tags are read from the active database configuration.

## Frontend — Angular

First run `cd frontend` from the repository directory. Run the remaining commands in this section from `frontend`:

| Command | What it does |
|---|---|
| `cd frontend` | Moves into the Angular project directory from the repository root. |
| `npm install` | Installs frontend packages using the package manifest and lock file. |
| `npm ci` | Performs a clean install matching `package-lock.json`; useful for repeatable builds. |
| `npm start` | Starts the Angular development server (normally at `http://localhost:4200`). |
| `npm run build` | Builds the Angular application using the configured production build. |
| `npm run watch` | Runs the development build in watch mode. |
| `npm test -- --watch=false` | Runs the Angular unit tests without watch mode. |

## Typical validation sequence

Run backend checks from `backend`, then frontend checks from `frontend`:

| Command | What it does |
|---|---|
| `python manage.py check` | Validates Django configuration and registered application checks. |
| `python manage.py makemigrations --check --dry-run` | Detects model changes that are not represented by migrations. |
| `python manage.py test` | Runs backend automated tests. |
| `npm test -- --watch=false` | Runs frontend automated tests once. |
| `npm run build` | Confirms the frontend compiles for production. |



## Automated email notification monitor

Before enabling notifications, configure SMTP credentials and recipient email addresses in the repository-root `.env`. Keep both email feature flags false until the local SMTP setup and role recipients have been verified.

Run from the `backend` directory in a dedicated PowerShell terminal:

| Command | What it does |
|---|---|
| `python manage.py run_email_monitor` | Starts continuous station-idle and PLC-disconnection email monitoring. Polls every 30 seconds by default. |
| `python manage.py run_email_monitor --interval 15` | Checks both monitors every 15 seconds. The interval must be at least one second. |
| `python manage.py run_email_monitor --once` | Executes one monitoring pass and exits; useful for local diagnosis. |
| `Ctrl+C` | Stops the foreground monitor cleanly and releases its local process lock. |

The monitor acquires a local process lock to prevent a second copy from running for the same checkout on the same computer. Keep it in a separate terminal from Django and Angular. It continues while the dashboard browser is closed. Do not run multiple monitor processes against a shared database from different machines.

### Email notification checks

Run from the `backend` directory:

| Command | What it does |
|---|---|
| `python manage.py test core.tests.test_email_notifications` | Runs the station email escalation, PLC disconnection and email-history API tests using Django's in-memory email backend. |
| `python manage.py check` | Runs Django system checks. |
| `python manage.py makemigrations --check --dry-run` | Checks that model definitions and committed migrations match. |
| `python manage.py migrate` | Applies the new email notification persistence migration and any other pending migrations. |

The read-only email notification history endpoint is `GET /api/v1/notifications/email/history/`. It returns up to 100 newest records by default; use `?limit=200` for the maximum. Super Users can see recipient addresses and delivery errors. Other authenticated users only receive records inside their assigned line scope, and recipient addresses are hidden.

Station escalation defaults are 900 / 1800 / 2700 / 3600 seconds (15 / 30 / 45 / 60 minutes). They can be changed with `STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS` through `STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS` in the repository-root `.env`; values must be strictly increasing. PLC disconnection defaults to 1800 eligible shift seconds (30 minutes) via `PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS`. Monitor intervals default to 30 seconds.


## Per-PLC tag failure mappings

Configure a tag's raw-value-to-reason dictionary in the PLC Excel import workbook's optional `State_Mapping_JSON` column. The import parser validates that the cell contains a JSON object. Example value:

```json
{"0": "PASS", "1": "Open Circuit", "2": "Short Circuit"}
```

The mapping belongs to that specific PLC tag. New production events retain an event-time snapshot of eligible tag configuration and mappings. Historical events created before the snapshot field was introduced are not backfilled with assumed current mappings.

Run from the `backend` directory:

| Command | What it does |
|---|---|
| `python manage.py test core.tests.test_failure_analysis` | Tests per-PLC tag failure-reason analysis. |
| `python manage.py test core.tests.test_plc_excel` | Tests workbook parsing and mapping validation. |
| `python manage.py test collector.tests.test_event_persistence` | Tests event persistence and tag configuration snapshots. |
| `python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING --limit 100` | Inspects recent failures that could not be classified from their stored event-time snapshot. |

## SMTP settings and email diagnosis

Run these commands from `backend`:

| Command | What it does |
|---|---|
| `python manage.py shell` | Opens Django shell for checking effective settings or running the Django mail test. |
| `python -c "import socket; s=socket.create_connection(('smtp.gmail.com',587),timeout=15); print('CONNECTED'); s.close()"` | Tests TCP reachability to Gmail port 587 only; it does not test TLS, SMTP authentication or message delivery. |
| `Test-NetConnection smtp.gmail.com -Port 587` | PowerShell TCP connectivity test for Gmail STARTTLS port. |
| `Test-NetConnection smtp.gmail.com -Port 465` | PowerShell TCP connectivity test for Gmail implicit SSL port. |

Use a provider-approved App Password or your organization's authorized SMTP relay. A TCP connectivity success does not establish that SMTP login or delivery works. Never paste credentials into issue reports or commit them to Git.
