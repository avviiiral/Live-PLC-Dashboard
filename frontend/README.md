# Live PLC Dashboard — Angular frontend

This directory contains the Angular frontend for the IIoT 4.0 Live PLC Dashboard. It provides the authenticated production Overview, PLC Configuration, user-management, station-management and email-notification-history interfaces and communicates with the Django REST API.

For the full system architecture, backend setup, environment variables, PLC configuration, collector operation, analytics API, and hardware validation guidance, see the [repository README](../README.md).

## Requirements

- Node.js and npm compatible with the versions used by this project.
- The Django backend running locally at `http://127.0.0.1:8000` (unless the API configuration is changed).
- A configured Django superuser for signing in and accessing PLC Configuration.

## Install dependencies

Run these commands from the `frontend` directory:

```powershell
npm install
```

## Start the development server

```powershell
npm start
```

Open [http://localhost:4200](http://localhost:4200). If Angular selects another port, use the URL printed in the terminal. The frontend origin must be allowed by the backend's CORS and CSRF settings.

## Production build

```powershell
npm run build
```

Build artifacts are written to `dist/iiot-dashboard`. Angular may report component-style budget warnings; these are distinct from compilation errors. A successful build ends with `Application bundle generation complete`.

## Tests

Run the frontend test suite with the script configured in `package.json`:

```powershell
npm test -- --watch=false
```

## Overview dashboard

The Overview page supports plant, production-line, and station scope, a production-date filter, near-live production summaries, hourly production, cycle-time and PASS/FAIL analytics, station/PLC comparisons, recent production events, station-level OEE, and a Monthly production panel.

The Monthly production panel is positioned at the bottom of the Overview page. Its month selector displays daily Production, PASS, and FAIL counts and monthly totals for the currently selected plant, line, or station scope. It is separate from the single-day filter used by the other Overview charts.

Machine state: below the production figures, four cards show Machine Running Time, Machine Idle Time, Machine Utilization and Unknown / Unmonitored Time for the selected scope and date, and the *Machine state* chart shows running, idle and unknown machine-minutes for every hour. Without a configured machine-state signal they show "Machine state tag not configured" instead of zeros. Idle alerts and recovery notifications appear bottom-right as dismissible, non-blocking notifications fed by the same 4-second refresh; each idle episode is announced once, also across page reloads. The data comes from `GET /api/v1/dashboard/machine-utilization/`; if that request fails, the production figures still load.

### Station status and browser push notifications

The Overview also shows each station's production-activity status across its active PLCs:

- **LIVE:** latest PASS/FAIL event is no more than 60 seconds old.
- **IDLE:** latest PASS/FAIL event is more than 60 seconds old.
- **NO DATA:** no PASS/FAIL event has been recorded for the station.

This status is based on production results, not a physical machine-state signal. PLC communication health is displayed separately. A station can become IDLE if its PLC or collector stops delivering results; use the connection status to help distinguish communication loss from an actual production stop.

The **Enable push notifications** control registers the signed-in user's browser subscription with Django. The browser must support notifications, Service Workers and Push API; notification permission must be granted; and the frontend must be served from localhost or HTTPS. The backend must have VAPID keys configured and its `send_station_status_push` management command running in a separate process. The first push is due after two minutes without a production result and repeats every two minutes during the same idle episode; a new PASS/FAIL event resets that episode.

For VAPID generation, backend migration, dispatcher startup, and browser troubleshooting, follow the root [README — Station status and browser push notifications](../README.md#station-status-and-browser-push-notifications).

## Backend dependency

The frontend does not collect PLC data directly. PLC communication, event detection, persistence, and analytics are handled by the Django backend and collector. Start and configure those services by following the root [README](../README.md).

## Email notification history

Users with the appropriate authenticated access can open the Email Notification History page to inspect email-monitor delivery records. The backend endpoint is `GET /api/v1/notifications/email/history/`. The server applies role/line visibility rules: Super Users can view recipient addresses and delivery errors, while scoped users see only records within their assigned line scope and recipient addresses are hidden.

The Angular page is a history/visibility interface; it does not run the email monitor in the browser. The Django `run_email_monitor` process must be running separately for new station-idle and PLC-disconnection alerts to be evaluated and delivered. See the root [README — Automated email notifications](../README.md#automated-email-notifications) for SMTP setup, threshold configuration, recipient requirements, and operations.


### Overall Equipment Effectiveness (OEE)

The Overview displays OEE using station-level Availability, Performance and Quality components returned by the Django dashboard API. The calculation uses each station's effective ideal cycle time and effective schedule:

- Availability = operating time ÷ net scheduled time × 100.
- Performance = ideal cycle time × total PASS/FAIL cycles ÷ operating time × 100.
- Quality = PASS cycles ÷ total PASS/FAIL cycles × 100.
- OEE = Availability × Performance × Quality ÷ 10,000.

For plant and line summaries, the frontend recomputes the aggregate from additive station time and production totals; it does not take a simple average of station OEE percentages. If an active station lacks a required input, aggregate OEE is shown as unavailable rather than silently excluding that station.

The backend currently infers OEE idle time from production-event gaps per PLC. It is not the physical machine-state utilization metric and is not the schedule-aware Station Status idle clock. Backend Performance is not capped at 100%. See the root [README — Overall Equipment Effectiveness](../README.md#overall-equipment-effectiveness-oee) for the detailed formula and limitations.
