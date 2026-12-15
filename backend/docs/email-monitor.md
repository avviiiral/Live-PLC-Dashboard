## Start the backend with automatic email monitoring

To run the Django development server and the configured email notification monitor
together in one terminal, use:

```powershell
python manage.py runserver_with_email_monitor
```

The command starts the email monitor only when at least one of
`STATION_IDLE_EMAIL_ENABLED`, `PLC_DISCONNECTION_EMAIL_ENABLED`, or `CALIBRATION_PER_PIECE_EMAIL_ENABLED` is enabled.
It starts Django's development server as a separate child process and stops both
processes when the command is interrupted or either child exits.

Useful options:

```powershell
python manage.py runserver_with_email_monitor 127.0.0.1:8000
python manage.py runserver_with_email_monitor --monitor-interval 15
python manage.py runserver_with_email_monitor --no-email-monitor
python manage.py runserver_with_email_monitor --noreload
```

The existing `run_email_monitor` command remains available for running the
notification monitor independently. This coordinated command is intended for local
development; production deployments should run the web server and monitor as
separately supervised services/processes.


## Line calibration-per-piece alert

The monitor also checks each active production line's current production-day
metric using the same definition as the Overview KPI:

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
