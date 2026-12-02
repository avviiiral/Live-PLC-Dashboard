import logging

from django.conf import settings
from django.contrib.staticfiles.management.commands.runserver import (
    Command as StaticFilesRunserverCommand,
)

from collector.services.runtime import collector_runtime

logger = logging.getLogger(__name__)


class Command(StaticFilesRunserverCommand):
    """Run Django and, when enabled, its local database-backed PLC collectors."""

    def inner_run(self, *args, **options):
        try:
            collector_runtime.start(enabled=settings.COLLECTION_ENABLED)
            return super().inner_run(*args, **options)
        except Exception:
            logger.exception("Django runserver could not start the PLC collector runtime.")
            raise
        finally:
            collector_runtime.stop()
