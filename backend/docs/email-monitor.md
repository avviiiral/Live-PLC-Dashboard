## Start the backend with automatic email monitoring

The standard Django development-server command now starts the configured email
notification monitor automatically:

```powershell
python manage.py runserver 127.0.0.1:8000
```

The monitor starts only when at least one of
`STATION_IDLE_EMAIL_ENABLED`, `PLC_DISCONNECTION_EMAIL_ENABLED`, or
`CALIBRATION_PER_PIECE_EMAIL_ENABLED` is enabled in the repository-root
`.env` file. It starts in the autoreloader's serving process (not the watcher
process), and is stopped when the development server exits.

To run the server without the monitor for a one-off session:

```powershell
python manage.py runserver 127.0.0.1:8000 --no-email-monitor
```

To override the monitor polling interval:

```powershell
python manage.py runserver 127.0.0.1:8000 --email-monitor-interval 15
```

The monitor can still be run independently with `python manage.py run_email_monitor`.
For a coordinated server/monitor process without changing the standard
`runserver` behavior, `python manage.py runserver_with_email_monitor` also
remains available. These commands are intended for local development; production
deployments should run the web server and monitor as separately supervised services.

## Line calibration-per-piece alert

The monitor checks each active production line's current production-day metric:

`Avg. Calibration Per Piece = Total production cycles / PASS cycles`

When the value is strictly greater than the configured threshold (default `1.5`),
an email is sent to active Line Head users assigned to that production line.
Each recipient receives at most one alert per line per production date; failed
deliveries are retried using the existing email retry/backoff mechanism.

Enable the feature in the repository-root `.env`:

```env
CALIBRATION_PER_PIECE_EMAIL_ENABLED=True
CALIBRATION_PER_PIECE_EMAIL_THRESHOLD=1.5
```

The monitor uses `PRODUCTION_REPORTING_TIMEZONE` to determine the production date.
If a line has no PASS cycles yet, its ratio is undefined and no alert is sent.
