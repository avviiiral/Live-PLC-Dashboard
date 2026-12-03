import importlib
from datetime import date, datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.apps import apps
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from core.models import ProductionEvent
from core.services.time_buckets import hour_bucket_for, hour_starts_between, local_day_bounds
from core.tests.factories import ist, make_event, make_station

UTC = dt_timezone.utc


class HourBucketTests(SimpleTestCase):
    def test_bucket_uses_reporting_timezone(self):
        bucket = hour_bucket_for(ist(2026, 12, 2, 10, 15, 7))
        self.assertEqual(bucket.production_date, date(2026, 12, 2))
        self.assertEqual(bucket.start, datetime(2026, 12, 2, 4, 30, tzinfo=UTC))
        self.assertEqual(bucket.end, datetime(2026, 12, 2, 5, 30, tzinfo=UTC))

    def test_hour_boundaries_are_half_open(self):
        self.assertEqual(hour_bucket_for(ist(2026, 12, 2, 10, 59, 59, 999999)).start, ist(2026, 12, 2, 10))
        self.assertEqual(hour_bucket_for(ist(2026, 12, 2, 11, 0, 0)).start, ist(2026, 12, 2, 11))

    def test_midnight_belongs_to_the_new_local_day(self):
        before = hour_bucket_for(ist(2026, 12, 1, 23, 59, 59))
        after = hour_bucket_for(ist(2026, 12, 2, 0, 0, 0))
        self.assertEqual((before.production_date, before.start), (date(2026, 12, 1), ist(2026, 12, 1, 23)))
        self.assertEqual(before.end, after.start)
        self.assertEqual((after.production_date, after.start), (date(2026, 12, 2), ist(2026, 12, 2, 0)))
        # 00:10 IST is still 1 December in UTC; the local date must win.
        self.assertEqual(hour_bucket_for(datetime(2026, 12, 1, 18, 40, tzinfo=UTC)).production_date, date(2026, 12, 2))

    def test_naive_timestamps_are_rejected(self):
        with self.assertRaises(ValueError):
            hour_bucket_for(datetime(2026, 12, 2, 10))

    def test_local_day_bounds_and_hours(self):
        start, end = local_day_bounds(date(2026, 12, 2), date(2026, 12, 2))
        self.assertEqual(start, datetime(2026, 12, 1, 18, 30, tzinfo=UTC))
        self.assertEqual(end, datetime(2026, 12, 2, 18, 30, tzinfo=UTC))
        self.assertEqual(len(list(hour_starts_between(start, end))), 24)

    @override_settings(PRODUCTION_REPORTING_TIMEZONE="America/New_York")
    def test_dst_fall_back_day_has_25_distinct_hours(self):
        start, end = local_day_bounds(date(2026, 11, 1), date(2026, 11, 1))
        hours = list(hour_starts_between(start, end))
        self.assertEqual(len(hours), 25)
        first_1am = datetime(2026, 11, 1, 1, 30, tzinfo=ZoneInfo("America/New_York"))
        second_1am = datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=ZoneInfo("America/New_York"))
        self.assertNotEqual(hour_bucket_for(first_1am).start, hour_bucket_for(second_1am).start)
        self.assertEqual(hour_bucket_for(second_1am).start - hour_bucket_for(first_1am).start, timedelta(hours=1))


class LedgerBucketTests(TestCase):
    def test_saving_an_event_assigns_its_bucket(self):
        event = make_event(make_station(), ist(2026, 12, 2, 23, 59, 59))
        event.refresh_from_db()
        self.assertEqual(event.production_date, date(2026, 12, 2))
        self.assertEqual(event.hour_bucket_start, ist(2026, 12, 2, 23))
        self.assertEqual(event.hour_bucket_end, ist(2026, 12, 3, 0))

    def test_migration_backfills_existing_events(self):
        event = make_event(make_station(), ist(2026, 12, 2, 9, 45))
        ProductionEvent.objects.filter(pk=event.pk).update(production_date=None, hour_bucket_start=None, hour_bucket_end=None)
        migration = importlib.import_module("core.migrations.0004_station_analytics")
        migration.backfill_event_hour_buckets(apps, SimpleNamespace(connection=connection))
        event.refresh_from_db()
        self.assertEqual((event.production_date, event.hour_bucket_start), (date(2026, 12, 2), ist(2026, 12, 2, 9)))
        self.assertIsNone(event.cycle_time_seconds)
