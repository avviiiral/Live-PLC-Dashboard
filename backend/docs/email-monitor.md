## Start the backend with automatic email monitoring

To run the Django development server and the configured email notification monitor
together in one terminal, use:

```powershell
python manage.py runserver_with_email_monitor
```

The command starts the email monitor only when at least one of
`STATION_IDLE_EMAIL_ENABLED` or `PLC_DISCONNECTION_EMAIL_ENABLED` is enabled.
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
