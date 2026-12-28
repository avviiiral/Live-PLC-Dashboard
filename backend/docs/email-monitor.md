# Automated email monitor

This document describes the email-monitor implementation in the IIoT 4.0 dashboard. Its schedule-aware station-idle calculation is shared with the Station Status service. Hiding the live Station Status panel for historical dashboard dates is a presentation rule only; it does not change email-monitor evaluation or persisted delivery history. The monitor evaluates station-idle escalation, per-PLC communication outages, and line calibration-per-piece alerts.

## How the monitor starts

The standard custom Django `runserver` command starts the collector runtime and, when email notifications are enabled, launches the `run_email_monitor` management command as a child process.

Run from `backend`:

```powershell
python manage.py runserver 127.0.0.1:8000
```

The email-monitor child starts when at least one feature flag is true:

- `STATION_IDLE_EMAIL_ENABLED`
- `PLC_DISCONNECTION_EMAIL_ENABLED`
- `CALIBRATION_PER_PIECE_EMAIL_ENABLED`

The monitor is started from the serving process's `inner_run` lifecycle, not `AppConfig.ready()`. This avoids creating duplicate long-running processes in the development-server autoreloader watcher. When the Django server exits, the child monitor is terminated. The collector runtime is stopped during the same shutdown path.

To start the server without automatic email monitoring for one run:

```powershell
python manage.py runserver 127.0.0.1:8000 --no-email-monitor
```

To override the auto-started monitor's poll interval:

```powershell
python manage.py runserver 127.0.0.1:8000 --email-monitor-interval 15
```

The interval must be at least one second. `--no-email-monitor` does not disable the collector; collector startup is still controlled by `COLLECTION_ENABLED`.

### Standalone operation

The monitor can run independently from the web server:

```powershell
python manage.py run_email_monitor
python manage.py run_email_monitor --once
python manage.py run_email_monitor --interval 15
```

The default interval is the smaller of `STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS` and `PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS`, both 30 seconds by default. `--once` performs one pass and exits. The minimum interval is one second.

Do not run the standalone monitor while the standard `runserver` process has already auto-started it. `run_email_monitor` acquires a process lock derived from the checkout's backend path and stored in the operating system temporary directory. It prevents a duplicate monitor for the same checkout on the same computer. It is not a distributed lock across two machines connected to the same database; operators must ensure only one monitor service owns a shared database.

The older `runserver_with_email_monitor` wrapper is not required for the current startup behavior. Use the standard `runserver` command, which already starts the configured collector and email monitor.

## SMTP configuration

Django loads the root-level `.env`. Configure SMTP and sender fields there:

```dotenv
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
EMAIL_HOST_USER=your-account@example.com
EMAIL_HOST_PASSWORD=your-provider-approved-app-password
DEFAULT_FROM_EMAIL=IIoT 4.0 Alerts <your-account@example.com>
EMAIL_TIMEOUT=20
```

For Gmail, use a provider-approved App Password where available, or use an organizational SMTP relay. Do not use a normal account password unless the provider explicitly supports it. For implicit SSL on port 465, set `EMAIL_USE_TLS=false` and `EMAIL_USE_SSL=true`. The backend rejects a configuration where both are true.

The email feature flags default to false. For the SMTP backend, turning on any email feature flag while `EMAIL_HOST` or `DEFAULT_FROM_EMAIL` is empty causes settings initialization to fail. Verify credentials and recipients before enabling alerts.

## Station-idle escalation

### Preconditions and idle-clock behavior

Station-idle monitoring uses the same `evaluate_station` schedule calculation used by the Station Status API. For a station to be monitored:

- a positive station-level no-result timeout must be configured in **Stations**;
- at least one effective enabled shift must exist;
- the station and its parent line/plant must be active; and
- a PASS/FAIL event must previously have been recorded.

The idle clock begins after the latest PASS/FAIL event. It accumulates eligible scheduled seconds only. Enabled shift breaks and maintenance intervals are excluded. The clock pauses outside enabled shifts and during breaks or maintenance.

The station's no-result timeout is a separate setting from the email escalation thresholds and from ideal cycle time. It is configured in minutes for the station; a blank value disables Station Status and station-idle escalation for that station.

The email episode begins when the configured station idle timeout is reached. The escalation timer is then evaluated against the email thresholds below. The default threshold variables are:

```dotenv
STATION_IDLE_EMAIL_ENABLED=true
STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS=30
STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS=900
STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS=1800
STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS=2700
STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS=3600
```

The four thresholds must be positive and strictly increasing. For a temporary local test, lower them (for example, 30/60/90/120 seconds) and restore the production values afterwards. Changing these email thresholds does not change the station's no-result idle timeout or the browser push repeat interval.

### Escalation recipients

| Confirmed eligible idle time | Role | Recipient scope |
|---:|---|---|
| 15 minutes | Line Head and Maintenance | Active users whose assigned line scope includes the station's line |
| 30 minutes | HOD / Manager | Active users whose plant-derived line scope includes the station's line |
| 45 minutes | Production Head | Active users whose assigned plant scope includes the station's line |
| 60 minutes | Plant Head | Active users whose assigned plant scope includes the station's line |

Only valid email addresses on active accounts are used. Addresses are deduplicated. Station-idle escalation does not send to Super Users automatically unless they also have one of the relevant operational roles and scope.

Each station's active idle episode is persisted. Each recipient/escalation-level combination has its own `StationIdleEmailLog`. A successful log is not sent again on every polling pass. Failed deliveries remain retryable with bounded exponential backoff: 1, 2, 4, 8, 16, 32 and then 60 minutes.

A new PASS/FAIL event closes the episode. When maintenance starts, the active episode is closed with maintenance status. If maintenance starts and ends between two monitor polls, the persisted maintenance history is checked so the earlier episode is still closed. A subsequent idle episode is eligible after maintenance if no new result is received.

No valid recipient is a configuration/recipient issue, not a successful email. The monitor logs a clear error for the missing role/scope recipient.

## PLC disconnection alerts

PLC connection monitoring is independent for every active PLC. It reads the existing `PLCLiveSnapshot` connection status, last successful read and last attempt. Lack of production events does not create a PLC outage by itself.

A snapshot is required. A missing snapshot or `UNKNOWN` status is skipped. A fresh `CONNECTED` snapshot ends an active outage episode. A stale connected snapshot is treated as not currently connected once its last-successful-read age exceeds the same effective stale window used by dashboard connectivity.

The default threshold is 1,800 eligible shift seconds (30 minutes):

```dotenv
PLC_DISCONNECTION_EMAIL_ENABLED=true
PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS=1800
PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS=30
```

Eligible outage time accumulates during enabled shift intervals and excludes enabled shift breaks. It is persisted in `PLCConnectionEpisode`, including its last accumulation checkpoint, so monitor restarts do not reset the timer. A configured enabled shift schedule is required for eligible time to accrue. The PLC's station ideal cycle time and station no-result timeout are not prerequisites for PLC outage monitoring.

Alerts are sent to active Django Super User accounts with valid email addresses. The monitor does not infer recipients from a production-line role. If no active Super User with a valid email exists, it logs the missing recipient.

Each recipient delivery is recorded in `PLCConnectionEmailLog`. A reconnection closes the current episode; a later communication loss creates a new episode.

## Calibration-per-piece alerts

The monitor also evaluates each active production line for the current production date, based on `PRODUCTION_REPORTING_TIMEZONE`.

```text
Avg. Calibration Per Piece = Total production cycles / PASS cycles
```

An alert is due only when the line has at least one PASS and the calculated ratio is strictly greater than the configured threshold. The default threshold is `1.5`.

```dotenv
CALIBRATION_PER_PIECE_EMAIL_ENABLED=true
CALIBRATION_PER_PIECE_EMAIL_THRESHOLD=1.5
```

These variables are supported by Django settings but are not currently included in `.env.example`; add them to the private root `.env` when using this alert.

Recipients are active Line Head accounts assigned to the relevant line and having valid email addresses. `LineCalibrationEmailLog` stores a recipient record per line and production date. The same retry/backoff delivery service is used for failures. Each recipient is alerted at most once per line/production date after successful delivery.

Calibration-per-piece notifications are currently not included in `GET /api/v1/notifications/email/history/`; that endpoint exposes station-idle and PLC-disconnection delivery logs only.

## Email history API

Endpoint:

`GET /api/v1/notifications/email/history/`

- Requires authentication and a user profile for non-superusers.
- Default `limit` is 100; allowed range is 1–200.
- Super Users can see recipient email addresses and full delivery error text.
- Other authenticated users see only records within their assigned line scope; recipient addresses are hidden and error details are reduced to a generic delivery-failed message.
- Results combine station-idle and PLC-disconnection delivery logs and are sorted newest-first.
- Calibration-per-piece log rows are not included in the current history response.

## Test and diagnostic commands

Run from `backend`:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test core.tests.test_email_notifications
python manage.py test core.tests.test_calibration_per_piece_email
```

The automated email tests use Django's test email backend. They validate monitor decisions, recipient selection, persisted delivery state and API visibility; they do not contact a real SMTP server.

For a single manual monitoring pass:

```powershell
python manage.py run_email_monitor --once
```

For a temporary accelerated monitor loop:

```powershell
python manage.py run_email_monitor --interval 5
```

Use a one-shot run or an accelerated standalone process only when no auto-started monitor owns the local lock.

## SMTP troubleshooting

1. Confirm the root `.env` is loaded and Django was restarted after editing it.
2. Confirm `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS` / `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` and `DEFAULT_FROM_EMAIL`.
3. Confirm exactly one transport mode is selected: STARTTLS or implicit SSL.
4. Confirm the provider allows SMTP access and the credential is an approved App Password or relay credential.
5. Inspect the monitor console and corresponding log model for the stored error and retry time.
6. Verify each recipient account is active, its email is valid, and its operational role/scope is correct.

A command such as `Test-NetConnection smtp.gmail.com -Port 587` checks TCP reachability only. It does not verify TLS, SMTP AUTH, sender permissions or final message delivery. `SMTPServerDisconnected` may occur during server greeting, TLS negotiation, authentication or message transmission; check the complete Django error and provider policy rather than assuming the password alone is wrong.

Never commit SMTP passwords, App Passwords, `.env`, private VAPID keys or real PLC credentials.
