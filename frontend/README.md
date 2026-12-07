# Live PLC Dashboard — Angular frontend

This directory contains the Angular frontend for the IIoT 4.0 Live PLC Dashboard. It provides the authenticated production Overview and PLC Configuration interfaces and communicates with the Django REST API.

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

The Overview page supports plant, production-line, and station scope, a production-date filter, near-live production summaries, hourly production, cycle-time and PASS/FAIL analytics, station/PLC comparisons, recent production events, and a Monthly production panel.

The Monthly production panel is positioned at the bottom of the Overview page. Its month selector displays daily Production, PASS, and FAIL counts and monthly totals for the currently selected plant, line, or station scope. It is separate from the single-day filter used by the other Overview charts.

Machine state: below the production figures, four cards show Machine Running Time, Machine Idle Time, Machine Utilization and Unknown / Unmonitored Time for the selected scope and date, and the *Machine state* chart shows running, idle and unknown machine-minutes for every hour. Without a configured machine-state signal they show "Machine state tag not configured" instead of zeros. Idle alerts and recovery notifications appear bottom-right as dismissible, non-blocking notifications fed by the same 4-second refresh; each idle episode is announced once, also across page reloads. The data comes from `GET /api/v1/dashboard/machine-utilization/`; if that request fails, the production figures still load.

## Backend dependency

The frontend does not collect PLC data directly. PLC communication, event detection, persistence, and analytics are handled by the Django backend and collector. Start and configure those services by following the root [README](../README.md).