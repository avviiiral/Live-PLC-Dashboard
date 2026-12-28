# Commands Reference

Windows PowerShell examples are used throughout. Run each command from the directory stated above it. Replace example IDs and station identifiers with values from the database.

## Git and branch workflow

Run from the repository directory.

| Command | Purpose |
|---|---|
| `git clone https://github.com/avviiiral/Live-PLC-Dashboard.git` | Clone the repository. |
| `git fetch origin` | Download remote refs without changing the working tree. |
| `git switch feature/oee-net-scheduled-operating-time-2026-12-28` | Switch to the branch documented by this reference. |
| `git pull --ff-only origin feature/oee-net-scheduled-operating-time-2026-12-28` | Fast-forward this branch from its matching remote branch only. |
| `git switch main` | Switch to the integration branch. |
| `git pull --ff-only origin main` | Fast-forward local main from origin/main. |
| `git status --short --branch` | Show current branch and working-tree changes. |
| `git branch --show-current` | Print the current branch. |
| `git log -5 --oneline` | Show the five latest commits. |
| `git diff --check` | Check the current diff for whitespace errors. |
| `git diff --name-only origin/main...HEAD` | List paths changed relative to main after fetching origin. |
| `git diff origin/main...HEAD -- '*.md'` | Review only Markdown changes relative to main. |
| `git diff --stat origin/main...HEAD` | Summarize the branch diff relative to main. |

Do not run `git pull origin main` while on the feature branch as an everyday update operation. Update the feature branch from its own remote ref. Review and merge into `main` only after inspecting and validating the changes.

## Check installed versions

Run from any PowerShell directory:

| Command | Purpose |
|---|---|
| `py -0p` | List Python versions registered with the Windows Python launcher. |
| `python --version` | Show the Python version selected on PATH. |
| `py --version` | Show the Python launcher version. |
| `python -m pip --version` | Show pip version and the Python environment it belongs to. |
| `node --version` | Show Node.js version. |
| `npm --version` | Show npm version. |

Run from the repository root to inspect installed dependencies:

| Command | Purpose |
|---|---|
| `python -m pip show Django djangorestframework django-cors-headers python-dotenv python-snap7 psycopg openpyxl pywebpush` | Show installed metadata for the main backend dependencies. |
| `npm list --depth=0` | List installed frontend top-level packages. |
| `npm ls @angular/core @angular/cli typescript rxjs vitest` | Show installed Angular, TypeScript, RxJS and Vitest versions. |

## Create the local environment

Run from the repository root:

| Command | Purpose |
|---|---|
| `py -3.12 -m venv .venv` | Create a Python 3.12 virtual environment. Use another installed compatible version if needed. |
| `.\.venv\Scripts\Activate.ps1` | Activate it in the current PowerShell session. |
| `deactivate` | Exit the active virtual environment. |
| `if (-not (Test-Path .env)) { Copy-Item .env.example .env }` | Create root .env without overwriting an existing one. |
| `python -m pip install --upgrade pip` | Upgrade pip. |
| `pip install -r backend\requirements.txt` | Install backend requirements. |
| `python scripts/generate_secrets.py` | Generate the Django secret and browser-push VAPID keys; run from the repository root. |

Do not commit `.env`, `backend/vapid_private.pem`, or private PLC configuration. Do not regenerate VAPID keys after browsers subscribe unless users can subscribe again.

## Backend — Django

First run `cd backend` from the repository root. Run the remaining backend commands from `backend`.

| Command | Purpose |
|---|---|
| `cd backend` | Move into the Django project directory. |
| `python manage.py check` | Run Django system checks. |
| `python manage.py makemigrations --check --dry-run` | Check for model changes not represented by migrations. |
| `python manage.py showmigrations` | List migrations and applied status. |
| `python manage.py migrate` | Apply pending database migrations. |
| `python manage.py createsuperuser` | Create a Django administrator account. |
| `python manage.py runserver 127.0.0.1:8000` | Start custom runserver. Starts collector if COLLECTION_ENABLED=true and email monitor if any email feature flag is enabled. |
| `python manage.py runserver 127.0.0.1:8000 --no-email-monitor` | Start the server without its automatic email-monitor child. Collector behavior is unchanged. |
| `python manage.py runserver 127.0.0.1:8000 --email-monitor-interval 15` | Override automatic email monitor polling for this server run; minimum is one second. |
| `python manage.py test` | Run the full backend test suite. |
| `python manage.py shell` | Open the Django shell. |

### Focused backend tests

Run from `backend`:

| Command | Coverage |
|---|---|
| `python manage.py test collector.tests.test_station_runner` | Independent PLC runner behavior and event detector lifecycle. |
| `python manage.py test collector.tests.test_event_persistence` | Central and per-station persistence and event-time snapshots. |
| `python manage.py test core.tests.test_dashboard_api` | Dashboard API, analytics and OEE behavior. |
| `python manage.py test core.tests.test_email_notifications` | Station idle, PLC outage, calibration alert and email-history behavior. |
| `python manage.py test core.tests.test_failure_analysis` | Failure classification from event snapshots. |
| `python manage.py test core.tests.test_plc_excel` | Workbook parsing, column validation and tag mappings. |
| `python manage.py test core.tests.test_production_schedule` | Shift, break, timezone and schedule-aware elapsed time. |
| `python manage.py test core.tests.test_station_status` | Station Status API/service behavior. |
| `python manage.py test core.tests.test_user_hierarchy_permissions` | Role hierarchy, data scope and permissions. |

## PLC configuration and station tables

Run from `backend`:

| Command | Purpose |
|---|---|
| `python manage.py sync_plc_config --dry-run` | Validate and simulate importing the private `config/plc_config.json`; transaction is rolled back. |
| `python manage.py sync_plc_config` | Import the private JSON hierarchy and PLC configuration into the database. |
| `python manage.py sync_station_tables` | Create or extend physical production tables for configured stations. Safe to repeat. |
| `python manage.py sync_station_tables --station-id 1` | Synchronize the station whose database primary key is 1. |
| `python manage.py sync_station_tables --include-inactive` | Also synchronize inactive station tables; no table is deleted. |
| `python manage.py sync_station_tables --backfill` | Copy existing central ledger events to their station tables; event UUIDs prevent duplicates. |
| `python manage.py sync_station_tables --station-id 1 --backfill` | Synchronize and backfill one station's table. |

### Failure-reason diagnostic

Run from `backend`:

```powershell
python manage.py diagnose_unclassified_failures --station-id MIDDLE-TESTING --limit 100
```

The station argument is its configured `station_id`, not the Django database primary key. The command is read-only. It inspects recent failed events and their stored event-time PLC/tag configuration snapshots. It does not invent or backfill mappings.

## Station Status browser-push dispatcher

Run from `backend`, in a separate terminal from Django:

| Command | Purpose |
|---|---|
| `python manage.py send_station_status_push` | Continuously dispatch due schedule-aware Station Status push notifications; default check interval is 5 seconds. |
| `python manage.py send_station_status_push --interval 10` | Check every 10 seconds. |
| `python manage.py send_station_status_push --once` | Run one dispatch pass and exit. |

The dispatcher is not started automatically by `runserver`. Run one dispatcher process per database. It uses VAPID keys and persisted browser subscriptions/checkpoints.

## PLC signal diagnostic

Use only for diagnosing a configured physical Siemens S7 station. Run from `backend` and stop the normal collector first to avoid a duplicate PLC session.

| Command | Purpose |
|---|---|
| `python manage.py monitor_cycle_signals --station-id MIDDLE-TESTING` | Read configured PLC result signals for the default diagnostic duration and interval. |
| `python manage.py monitor_cycle_signals --station-id MIDDLE-TESTING --duration 300 --interval 0.2` | Read the result signal for 300 seconds at a 0.2-second cadence. |

The diagnostic reads configured PLC memory. It does not write to the PLC. IPs, rack/slot and the result tag address come from active database configuration. The command also has a diagnostic-only optional lookup for an MW438 start-time signal or tags named start_time/start_time_mw438; this is not part of normal collector event detection.

## Automated email notification monitor

The custom `runserver` command starts `run_email_monitor` automatically when at least one of these flags is enabled:

- `STATION_IDLE_EMAIL_ENABLED`
- `PLC_DISCONNECTION_EMAIL_ENABLED`
- `CALIBRATION_PER_PIECE_EMAIL_ENABLED`

When using the normal `runserver` command with an email flag enabled, do **not** start another monitor manually.

For a standalone monitor, run from `backend`:

| Command | Purpose |
|---|---|
| `python manage.py run_email_monitor` | Run station-idle, PLC-disconnection and calibration-per-piece monitoring continuously. |
| `python manage.py run_email_monitor --interval 15` | Override the monitor loop interval to 15 seconds; minimum one second. |
| `python manage.py run_email_monitor --once` | Run one monitoring pass and exit. |
| `Ctrl+C` | Stop the foreground standalone monitor cleanly. |

The default loop interval is the smaller of `STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS` and `PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS` (both default to 30 seconds). There is no separate calibration interval. The standalone command acquires a local lock for this checkout on this computer; it is not a distributed lock across machines sharing a database.

### Email notification checks

Run from `backend`:

| Command | Purpose |
|---|---|
| `python manage.py test core.tests.test_email_notifications` | Test email monitor rules and history API with the test email backend. |
| `python manage.py check` | Validate Django settings and app checks. |
| `python manage.py makemigrations --check --dry-run` | Verify model/migration consistency. |
| `python manage.py migrate` | Apply notification and other pending migrations. |

Email history is read-only at `GET /api/v1/notifications/email/history/`. It returns at most 200 records (100 by default) for station-idle and PLC-disconnection messages. The current history API does not include calibration-per-piece email log rows.

### SMTP settings and email diagnosis

Use the root `.env` and a provider-approved App Password or organizational relay. Never put credentials into Git or issue reports.

| Command | Purpose |
|---|---|
| `python -c "import socket; s=socket.create_connection(('smtp.gmail.com',587),timeout=15); print('CONNECTED'); s.close()"` | Test TCP reachability to Gmail port 587 only. It does not test TLS, SMTP authentication or delivery. |
| `Test-NetConnection smtp.gmail.com -Port 587` | PowerShell connectivity test for Gmail STARTTLS port. |
| `Test-NetConnection smtp.gmail.com -Port 465` | PowerShell connectivity test for Gmail implicit SSL port. |

Gmail STARTTLS normally uses port 587 with `EMAIL_USE_TLS=true` and `EMAIL_USE_SSL=false`. Implicit SSL normally uses port 465 with `EMAIL_USE_TLS=false` and `EMAIL_USE_SSL=true`. Do not enable both. A TCP connection is not proof that SMTP login or email delivery succeeds.

## Frontend — Angular

First run `cd frontend` from the repository root. Run the remaining commands in `frontend`.

| Command | Purpose |
|---|---|
| `cd frontend` | Move into the Angular project directory. |
| `npm install` | Install dependencies. |
| `npm ci` | Clean install matching `package-lock.json`; preferred for repeatable validation. |
| `npm start` | Start Angular development server, normally at `http://localhost:4200`. |
| `npm run build` | Run the configured frontend build. |
| `npm run watch` | Rebuild development output when files change. |
| `npm test -- --watch=false` | Run frontend unit tests without watch mode. |

## Typical validation sequence

Run backend checks from `backend`, then frontend checks from `frontend`:

```powershell
# Backend
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test

# Frontend (from the frontend directory)
npm ci
npm test -- --watch=false
npm run build
```

## Local branch review and integration

The current implementation branch documented here is `feature/oee-net-scheduled-operating-time-2026-12-28`. No pull request is required by this workflow; review and merge the branch into `main` directly when ready.

For a documentation-only review before integrating this branch:

```powershell
git fetch origin
git switch feature/oee-net-scheduled-operating-time-2026-12-28
git pull --ff-only origin feature/oee-net-scheduled-operating-time-2026-12-28
git status --short --branch
git diff --name-only origin/main...HEAD
git diff origin/main...HEAD -- '*.md'
git diff --check
```

Confirm that only the intended Markdown files differ. Review the complete rendered Markdown files on GitHub before merging. This reference does not create or require a pull request; integrate the branch only when the documentation review is complete.
