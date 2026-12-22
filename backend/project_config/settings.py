import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent
load_dotenv(ROOT_DIR / ".env", override=False)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def env_positive_number(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a positive number.") from exc
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive number.")
    return value


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY or SECRET_KEY == "replace-with-a-long-random-secret":
    raise RuntimeError("DJANGO_SECRET_KEY is missing or insecure. Configure it in the root .env file.")

DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "core",
    "django.contrib.staticfiles", "rest_framework", "corsheaders", "collector",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "project_config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "project_config.wsgi.application"
ASGI_APPLICATION = "project_config.asgi.application"

DB_ENGINE = os.getenv("DB_ENGINE", "sqlite").strip().lower()
if DB_ENGINE == "sqlite":
    sqlite_path = Path(os.getenv("SQLITE_PATH", "backend/db.sqlite3"))
    if not sqlite_path.is_absolute():
        sqlite_path = ROOT_DIR / sqlite_path
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite_options = {
        "timeout": 20,
        # Collector threads and API requests write concurrently. IMMEDIATE
        # transactions take the write lock up front and avoid lock-upgrade
        # deadlocks ("database is locked") between threads.
        "transaction_mode": "IMMEDIATE",
    }
    if env_bool("SQLITE_WAL", False):
        # Optional: lets dashboard reads proceed while the collector writes.
        sqlite_options["init_command"] = "PRAGMA journal_mode=WAL;"
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3", "NAME": sqlite_path,
        "OPTIONS": sqlite_options,
    }}
elif DB_ENGINE in {"postgres", "postgresql"}:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "iiot_dashboard"),
        "USER": os.getenv("DB_USER", "postgres"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }}
else:
    raise RuntimeError(f"Unsupported DB_ENGINE '{DB_ENGINE}'. Use sqlite or postgresql.")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator", "OPTIONS": {"max_similarity": 0.9}},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:4200,http://127.0.0.1:4200",
)
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    ",".join(CORS_ALLOWED_ORIGINS),
)

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.BasicAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

# Production analytics
PRODUCTION_REPORTING_TIMEZONE = os.getenv("PRODUCTION_REPORTING_TIMEZONE", "Asia/Kolkata").strip()
try:
    ZoneInfo(PRODUCTION_REPORTING_TIMEZONE)
except (ZoneInfoNotFoundError, ValueError) as exc:
    raise RuntimeError(
        f"PRODUCTION_REPORTING_TIMEZONE '{PRODUCTION_REPORTING_TIMEZONE}' is not a valid IANA timezone."
    ) from exc
# A PLC snapshot older than max(this, 3 x station polling interval) is reported as stale.
LIVE_SNAPSHOT_STALE_SECONDS = env_positive_number("LIVE_SNAPSHOT_STALE_SECONDS", 15)
# Maximum date range accepted by the hourly/summary analytics endpoints.
DASHBOARD_MAX_RANGE_DAYS = int(env_positive_number("DASHBOARD_MAX_RANGE_DAYS", 31))
# A cycle-time measurement is discarded (stored as NULL) if two consecutive
# successful reads of the PLC during the cycle are further apart than this
# multiple of the station polling interval (e.g. a stalled collector thread).
CYCLE_TIME_MAX_POLL_GAP_FACTOR = env_positive_number("CYCLE_TIME_MAX_POLL_GAP_FACTOR", 5)
# Default idle-alert threshold; a station's machine_state_config may override it.
MACHINE_IDLE_ALERT_THRESHOLD_SECONDS = env_positive_number("MACHINE_IDLE_ALERT_THRESHOLD_SECONDS", 900)

# Browser Web Push. Station IDLE rules (2 x ideal cycle time + 30 s of scheduled
# time, repeat every 120 s) are fixed in core.services.production_schedule.
WEB_PUSH_VAPID_PUBLIC_KEY = os.getenv("WEB_PUSH_VAPID_PUBLIC_KEY", "").strip()
WEB_PUSH_VAPID_PRIVATE_KEY = os.getenv("WEB_PUSH_VAPID_PRIVATE_KEY", "").strip()
WEB_PUSH_VAPID_CLAIMS_EMAIL = os.getenv("WEB_PUSH_VAPID_CLAIMS_EMAIL", "mailto:admin@example.com").strip()

# SMTP email notifications. Credentials are read only from the local environment.
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend"
).strip()
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
EMAIL_PORT = int(env_positive_number("EMAIL_PORT", 587))
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER).strip()
EMAIL_TIMEOUT = int(env_positive_number("EMAIL_TIMEOUT", 20))
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise RuntimeError("EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be enabled.")
STATION_IDLE_EMAIL_ENABLED = env_bool("STATION_IDLE_EMAIL_ENABLED", False)
STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS = int(
    env_positive_number("STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS", 30)
)
STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS = int(
    env_positive_number("STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS", 900)
)
STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS = int(
    env_positive_number("STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS", 1800)
)
STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS = int(
    env_positive_number("STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS", 2700)
)
STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS = int(
    env_positive_number("STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS", 3600)
)
CALIBRATION_PER_PIECE_EMAIL_ENABLED = env_bool("CALIBRATION_PER_PIECE_EMAIL_ENABLED", False)
CALIBRATION_PER_PIECE_EMAIL_THRESHOLD = env_positive_number(
    "CALIBRATION_PER_PIECE_EMAIL_THRESHOLD", 1.5
)
PLC_DISCONNECTION_EMAIL_ENABLED = env_bool("PLC_DISCONNECTION_EMAIL_ENABLED", False)
PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS = int(
    env_positive_number("PLC_DISCONNECTION_EMAIL_THRESHOLD_SECONDS", 1800)
)
PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS = int(
    env_positive_number("PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS", 30)
)

_station_idle_thresholds = (
    STATION_IDLE_EMAIL_THRESHOLD_1_SECONDS,
    STATION_IDLE_EMAIL_THRESHOLD_2_SECONDS,
    STATION_IDLE_EMAIL_THRESHOLD_3_SECONDS,
    STATION_IDLE_EMAIL_THRESHOLD_4_SECONDS,
)
if any(first >= second for first, second in zip(_station_idle_thresholds, _station_idle_thresholds[1:])):
    raise RuntimeError("Station idle email thresholds must be strictly increasing.")
if (
    EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
    and (STATION_IDLE_EMAIL_ENABLED or PLC_DISCONNECTION_EMAIL_ENABLED or CALIBRATION_PER_PIECE_EMAIL_ENABLED)
    and (not EMAIL_HOST or not DEFAULT_FROM_EMAIL)
):
    raise RuntimeError(
        "Email monitoring is enabled but EMAIL_HOST or DEFAULT_FROM_EMAIL is missing. "
        "Configure SMTP values in the repository-root .env file."
    )
EMAIL_MONITOR_INTERVAL_SECONDS = min(
    STATION_IDLE_EMAIL_MONITOR_INTERVAL_SECONDS,
    PLC_DISCONNECTION_MONITOR_INTERVAL_SECONDS,
)

COLLECTION_ENABLED = env_bool("COLLECTION_ENABLED", False)
PLC_MODE = os.getenv("PLC_MODE", "mock").strip().lower()
if PLC_MODE not in {"mock", "siemens"}:
    raise RuntimeError("PLC_MODE must be either 'mock' or 'siemens'.")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"standard": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "standard"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
