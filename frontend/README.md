# Live PLC Dashboard — Angular frontend

This directory contains the Angular application for the IIoT 4.0 Live PLC Dashboard. It provides the authenticated production Overview, PLC Configuration, Stations, User Management and Email Notification History interfaces. PLC communication and data persistence are handled by Django; the browser does not connect to PLCs directly.

For backend architecture, installation, environment configuration, workbook import, collector operation and full API details, see the [repository README](../README.md).

## Requirements

- Node.js and npm compatible with the committed `package-lock.json` (package manifest specifies npm 11.12.1).
- Django backend running at `http://127.0.0.1:8000`, unless the API configuration is changed.
- A Django superuser for the initial sign-in and PLC Configuration workflow.
- The root `.env` configured with the frontend origin in both CORS and CSRF trusted-origin settings.
- For push notifications: a supported browser, Service Worker, Push API, notification permission, VAPID keys, and localhost or HTTPS.

## Install dependencies

Run from this directory:

```powershell
npm ci
```

Use `npm install` when intentionally changing dependencies and regenerating the lock file.

## Start the development server

Run from `frontend`:

```powershell
npm start
```

Open `http://localhost:4200`. If Angular selects another port, use the URL printed by the CLI and add that exact origin to backend `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS`.

## Production build

```powershell
npm run build
```

The Angular build output is written to `dist/iiot-dashboard`. A successful build ends with Angular's application bundle generation complete message. Style-budget warnings, when present, should be distinguished from TypeScript/template compilation errors.

## Tests

Run the frontend test suite once without watch mode:

```powershell
npm test -- --watch=false
```

For a full validation sequence, also run `npm run build`.

## Authentication and navigation

The application uses Django session authentication and CSRF protection. The login page must be used before protected dashboard/configuration pages are available. The current-user endpoint supplies the role, scope and capability flags used to show the permitted navigation and controls. Backend authorization remains authoritative even when a control is hidden in Angular.

The main application areas are:

- **Overview:** scoped production and analytics dashboard.
- **PLC Configuration:** plant/line/station setup, event-detection configuration, PLC workbook preview and confirmation. This is a Super User-only workflow.
- **Stations:** shift/break settings, ideal cycle time, station idle timeout, maintenance state and station-specific analytics inputs.
- **User Management:** create and manage accounts within the caller's permitted reporting hierarchy.
- **Email Notifications:** read email delivery history within the caller's permitted scope.
- **Settings:** account/password and browser-notification controls available to the signed-in user.

## Overview dashboard

The Overview supports all-plants, plant, production-line and station scopes. Plant, line and station filters cascade; changing a parent filter clears selections below it. Production dates use the backend's configured reporting timezone. The page polls every four seconds while visible, avoids overlapping refresh requests, applies request timeouts, and marks the figures stale when successful updates stop.

The dashboard presents:

- Production total, PASS, FAIL and PASS rate.
- Average measured cycle time and the number of cycles with valid measured durations.
- Average Calibration Per Piece, calculated as total cycles ÷ PASS cycles; it is unavailable when PASS is zero.
- Configured ideal cycle time where the selected scope resolves to one station.
- Station-level and aggregate OEE where all required inputs are available.
- Top Not OK Reason and test-failure reason breakdown.
- Hourly PASS/FAIL production.
- Hourly OEE with OEE, Availability, Performance, Quality, PASS and total fields.
- Hourly failures by classified test reason.
- Cycle-time trend, station comparisons and PLC output details.
- Monthly production by day for the selected month.
- Recent production events.
- PLC communication state and latest tag values where the caller has permission.
- Station Status based on production-result activity.
- Physical machine-state utilization when a machine-state tag and mapping are configured.

The monthly production selector is independent of the production-date filter used by the other dashboard panels. The monthly response contains every calendar day in the selected month, including days with no events.

### Failure-reason charts

Failure analysis uses each failed event's stored event-time tag configuration snapshot. The master result tag must map its recorded value to `FAIL`. Only included measurement tags whose applicable mapping resolves their raw event value to `FAIL` are counted as test-failure reasons.

The pie chart's denominator is classified failed test occurrences, not unique products. One failed product can contribute multiple occurrences. The hourly failure chart shows classified reason series and intentionally does not show an Unclassified series. If failed products exist but no configured reason can be classified, the chart explains that no classified failure reasons are available.

Historical events are not reclassified from today's PLC tag configuration. Older events without a reliable event-time snapshot can remain unclassified. See [PLC configuration upload and event-time tag mapping](../docs/PLC_CONFIGURATION_UPLOAD.md).

### OEE presentation

The Overview shows Availability × Performance × Quality. OEE is calculated from additive station inputs and is then aggregated across lines and plants; station percentages are not averaged.

Each active PLC attached to a station is treated as an independent production resource. PLC count is read from the active database configuration, so stations with one, two, three or more PLCs use the same calculation without a fixed PLC count or PLC multiplier.

- **Scheduled resource time** = the station's enabled shift time after breaks, multiplied by the number of active PLCs.
- **Net scheduled resource time** = scheduled resource time minus station maintenance exclusions, also applied to every active PLC.
- **Operating time** = the sum of each active PLC's observed RUNNING intervals inside its eligible shift intervals.
- **Availability** = summed PLC operating time ÷ summed net scheduled resource time × 100.
- **Performance** = sum of station ideal cycle time × completed PASS/FAIL cycles ÷ summed PLC operating time × 100.
- **Quality** = PASS ÷ (PASS + FAIL) × 100.
- **OEE** = Availability × Performance × Quality ÷ 10,000.

PLC RUNNING/IDLE intervals are clipped to enabled shifts and exclude enabled breaks and station maintenance. An active PLC must have a machine-state tag and complete RUNNING/IDLE observation coverage for the measured scheduled period. Missing tags, UNKNOWN states or unobserved intervals make OEE unavailable; the dashboard does not infer PLC operating time from station-wide PASS/FAIL gaps. Station Status remains a separate station-level no-result clock and is not changed by this OEE calculation.

For the current production date, scheduled and operating resource time are measured only through the current instant. Historical dates use the full selected scheduled period. Performance is not capped at 100%; values above 100% remain visible for investigation when actual output exceeds the configured ideal rate. Display rounding is applied after calculations.

### Station Status

Station Status uses the latest PASS/FAIL result across all active PLCs at a station. It is a production-activity indicator, not a physical running-state sensor. The idle clock accumulates scheduled time only, pausing outside shifts and during enabled breaks and recorded maintenance.

A station's positive no-result timeout is configured in minutes and is separate from ideal cycle time. Status values include LIVE, IDLE, OUTSIDE SHIFT, ON BREAK, MAINTENANCE, NO DATA and NOT CONFIGURED. PLC connectivity is displayed separately so a missing result can be investigated against communication health.

### Physical machine-state utilization

Physical machine state requires a PLC tag with role `machine_state` and a station mapping of raw running and stopped values. Each PLC can have at most one machine-state tag. Unknown values, read failures, disconnected PLCs and unobserved periods are counted as unknown, not assumed to be running or idle.

The collector records state intervals through successful observations. The Overview's physical running/idle metrics are independent of Station Status and the OEE event-gap estimate. Without a configured tag and mapping, physical machine-state figures are unavailable rather than shown as zero.

## Stations and configuration workflows

The Stations page lets authorized users select their available plant, line and station. A production line can define a default ideal cycle time and shift/break schedule. Each station independently inherits or customizes its ideal cycle time and schedule. A station's no-result idle timeout is station-specific and can be left blank to disable inactivity monitoring.

Schedule editing is allowed to Super Users, Plant Heads, Production Heads and HOD / Managers. Maintenance editing is allowed to Super Users, Plant Heads, Production Heads, HOD / Managers and Maintenance users. Line Heads can read their assigned schedule but cannot edit it or start/end maintenance. An authorized maintenance update can include a manually entered maintenance start date/time and an optional 15-, 30-, 45- or 60-minute duration; omitting the duration keeps the interval open until it is ended manually.

The PLC Configuration page is restricted to Super Users. Its Excel preview validates the workbook without changes; confirmation applies the database replacement. The frontend does not hold PLC IPs or tag maps as source code defaults.

## User Management

User Management shows the accounts and role options the backend allows the current manager to administer. It stores first name, surname, email/login ID and WhatsApp number. The WhatsApp number is stored as contact information only; this application does not send messages through WhatsApp.

Role/scope creation and editing are enforced by the backend. Plant/Production Head access is plant-scoped, HOD / Manager inherits line scope from assigned plants, and Line Head/Maintenance accounts are assigned specific production lines. Non-superusers can update permitted details for their direct reports; role and scope changes are Super User-only. Initial passwords are generated by Django and shown once to the creating manager.

## Email Notification History

The Email Notifications page reads:

`GET /api/v1/notifications/email/history/`

It displays station-idle and PLC-disconnection delivery records. The default response limit is 100 and the maximum is 200. Super Users can see recipient email addresses and full delivery error details. Other users see only records in their assigned line scope; recipient addresses are hidden and error details are reduced.

The Angular page is read-only. It does not run the email monitor or send messages. The custom Django `runserver` command starts the email monitor automatically when one or more email feature flags are enabled. The monitor also supports standalone operation through `python manage.py run_email_monitor`.

**Current limitation:** calibration-per-piece email delivery is persisted in the backend's `LineCalibrationEmailLog` model but is not included in the current email-history API response/UI.

See [backend/docs/email-monitor.md](../backend/docs/email-monitor.md) for SMTP configuration, escalation thresholds, recipient resolution, startup behavior and troubleshooting.

## Browser push notifications

The Overview includes an Enable push notifications control for schedule-aware Station Status. It registers a browser subscription for the signed-in user. Push delivery requires VAPID keys and the separate backend command:

```powershell
cd backend
python manage.py send_station_status_push
```

The first push is due when the configured Station Status idle threshold is reached. Further pushes repeat every 120 eligible scheduled seconds while the same episode continues. The dispatcher is not started by Angular or by the email monitor. Run one dispatcher process per database.

## Backend dependency

The frontend does not collect PLC data or infer PLC IP/tag configuration. The Django backend and collector provide live snapshots, event persistence, schedules, user-scope enforcement, analytics and notifications. For a local environment, start Django from `backend`:

```powershell
python manage.py runserver 127.0.0.1:8000
```

If collection is enabled, this starts the database-configured collector runtime. If any email feature flag is enabled, it also starts the email-monitor child process. The browser push dispatcher remains a separate command.

For environment setup, migrations, PLC configuration, event detection, API details and validation commands, follow the [repository README](../README.md) and [commands reference](../commands.md).
