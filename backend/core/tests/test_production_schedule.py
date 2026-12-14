"""Schedule-aware idle clock and schedule validation, without the database."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from core.services.production_schedule import (
    Break, ScheduleError, Shift, active_seconds, idle_timeout_seconds, moment_after,
    notifications_reached, parse_shifts, schedule_state,
)

IST = ZoneInfo("Asia/Kolkata")
NEW_YORK = ZoneInfo("America/New_York")
ALL_DAYS = frozenset(range(1, 8))
MON_FRI = frozenset(range(1, 6))


def at(day, hour, minute=0, second=0, tz=IST):
    """Local time on a December 2026 day (7 = Monday)."""
    return datetime(2026, 12, day, hour, minute, second, tzinfo=tz)


def shift(start, end, days=ALL_DAYS, breaks=(), name="Shift"):
    return Shift(
        name, time.fromisoformat(start), time.fromisoformat(end), frozenset(days),
        tuple(Break(f"Break {i}", time.fromisoformat(a), time.fromisoformat(b)) for i, (a, b) in enumerate(breaks)),
    )


DAY = (shift("08:00", "17:00"),)


class ThresholdTests(SimpleTestCase):
    def test_user_entered_idle_timeout_minutes_are_converted_to_seconds(self):
        self.assertEqual(idle_timeout_seconds(2), 120)
        self.assertEqual(idle_timeout_seconds(2.5), 150)
        self.assertEqual(idle_timeout_seconds(3.5), 210)

    def test_missing_or_invalid_idle_timeout_has_no_threshold(self):
        for value in (None, 0, -5):
            self.assertIsNone(idle_timeout_seconds(value))

    def test_notification_ladder_starts_at_threshold_and_repeats_every_120_seconds(self):
        self.assertEqual(notifications_reached(119.9, 120), 0)
        self.assertEqual(notifications_reached(120, 120), 1)
        self.assertEqual(notifications_reached(239.9, 120), 1)
        self.assertEqual(notifications_reached(240, 120), 2)
        self.assertEqual(notifications_reached(None, 120), 0)


class IdleClockTests(SimpleTestCase):
    def test_wall_clock_counts_inside_a_single_shift(self):
        self.assertEqual(active_seconds(DAY, IST, at(7, 9), at(7, 9, 2)), 120)

    def test_window_entirely_outside_shift_has_zero_eligible_seconds(self):
        self.assertEqual(active_seconds(DAY, IST, at(7, 17), at(7, 18)), 0)
        self.assertEqual(active_seconds(DAY, IST, at(7, 6), at(7, 8)), 0)

    def test_window_entirely_inside_break_has_zero_eligible_seconds(self):
        shifts = (shift("08:00", "17:00", breaks=[("12:00", "12:30")]),)
        self.assertEqual(active_seconds(shifts, IST, at(7, 12, 5), at(7, 12, 20)), 0)

    def test_window_with_no_shift_intersection_does_not_return_negative_seconds(self):
        self.assertEqual(active_seconds(DAY, IST, at(7, 18), at(7, 17)), 0)


    def test_spec_example_break_pauses_the_clock(self):
        shifts = (shift("08:00", "17:00", breaks=[("12:01", "12:30")]),)
        last = at(7, 12)
        self.assertEqual(active_seconds(shifts, IST, last, at(7, 12, 30)), 60)
        self.assertEqual(active_seconds(shifts, IST, last, at(7, 12, 30, 59)), 119)
        self.assertEqual(moment_after(shifts, IST, last, 120, at(8, 0)), at(7, 12, 31))

    def test_accumulation_starts_at_the_next_shift_when_the_result_was_outside_one(self):
        self.assertEqual(active_seconds(DAY, IST, at(7, 6), at(7, 8, 1)), 60)
        self.assertEqual(moment_after(DAY, IST, at(7, 6), 120, at(8, 0)), at(7, 8, 2))

    def test_shift_end_pauses_and_next_shift_resumes_the_clock(self):
        last = at(7, 16, 59)
        self.assertEqual(active_seconds(DAY, IST, last, at(8, 7, 59)), 60)
        self.assertEqual(moment_after(DAY, IST, last, 120, at(9, 0)), at(8, 8, 1))

    def test_adjacent_shifts_accumulate_continuously(self):
        shifts = (shift("06:00", "14:00"), shift("14:00", "22:00"))
        self.assertEqual(active_seconds(shifts, IST, at(7, 13, 59), at(7, 14, 1)), 120)

    def test_multiple_breaks_are_all_excluded(self):
        shifts = (shift("08:00", "17:00", breaks=[("13:00", "13:30"), ("16:00", "16:15")]),)
        self.assertEqual(active_seconds(shifts, IST, at(7, 8), at(7, 17)), 9 * 3600 - 45 * 60)

    def test_maintenance_pauses_the_clock(self):
        maintenance = ((at(7, 10, 10), at(7, 10, 40)),)
        self.assertEqual(active_seconds(DAY, IST, at(7, 10), at(7, 11), maintenance), 30 * 60)

    def test_maintenance_overlapping_a_break_is_excluded_once(self):
        shifts = (shift("08:00", "17:00", breaks=[("13:00", "13:30")]),)
        maintenance = ((at(7, 13, 15), at(7, 13, 45)),)
        self.assertEqual(active_seconds(shifts, IST, at(7, 12), at(7, 14), maintenance), 75 * 60)

    def test_maintenance_beyond_shift_end_resumes_at_the_next_shift(self):
        shifts = (shift("08:00", "17:00"), shift("18:00", "22:00"))
        maintenance = ((at(7, 16, 50), at(7, 17, 20)),)
        self.assertEqual(active_seconds(shifts, IST, at(7, 16), at(7, 18, 10), maintenance), 60 * 60)

    def test_overnight_shift_spans_midnight(self):
        night = (shift("22:00", "06:00"),)
        self.assertEqual(active_seconds(night, IST, at(7, 23), at(8, 1)), 2 * 3600)
        self.assertEqual(active_seconds(night, IST, at(8, 5, 59), at(8, 22, 1)), 120)

    def test_break_inside_an_overnight_shift(self):
        night = (shift("22:00", "06:00", breaks=[("23:30", "00:15"), ("02:00", "02:30")]),)
        self.assertEqual(active_seconds(night, IST, at(7, 22), at(8, 6)), 8 * 3600 - 75 * 60)
        _, current_break = schedule_state(night, IST, at(8, 0, 5))
        assert current_break is not None
        self.assertEqual(current_break.name, "Break 0")

    def test_overnight_shift_belongs_to_its_start_working_day(self):
        # Monday-Friday nights: Friday night runs into Saturday, Sunday night does not run.
        night = (shift("22:00", "06:00", days=MON_FRI),)
        friday_night = active_seconds(night, IST, at(11, 21), at(12, 7))
        self.assertEqual(friday_night, 8 * 3600)
        weekend = active_seconds(night, IST, at(12, 5), at(14, 7))
        self.assertEqual(weekend, 3600)  # Saturday 05:00-06:00 only

    def test_shift_ending_at_midnight_and_24_hour_shift(self):
        self.assertEqual(active_seconds((shift("16:00", "00:00"),), IST, at(7, 0), at(8, 0)), 8 * 3600)
        self.assertEqual(active_seconds((shift("06:00", "06:00"),), IST, at(7, 0), at(9, 0)), 48 * 3600)

    def test_non_working_day_does_not_count(self):
        weekdays = (shift("08:00", "17:00", days=MON_FRI),)
        self.assertEqual(active_seconds(weekdays, IST, at(11, 16, 59), at(14, 8, 1)), 120)

    def test_no_shift_never_comes_due(self):
        self.assertEqual(active_seconds((), IST, at(7, 0), at(14, 0)), 0)
        self.assertIsNone(moment_after((), IST, at(7, 0), 1, at(14, 0)))

    def test_schedule_state_reports_shift_and_break(self):
        shifts = (shift("08:00", "17:00", breaks=[("13:00", "13:30")], name="Day"),)
        current_shift, current_break = schedule_state(shifts, IST, at(7, 12))
        assert current_shift is not None
        self.assertEqual(current_shift.name, "Day")
        self.assertIsNone(current_break)
        _, current_break = schedule_state(shifts, IST, at(7, 13, 10))
        assert current_break is not None
        self.assertEqual(current_break.name, "Break 0")
        self.assertEqual(schedule_state(shifts, IST, at(7, 17)), (None, None))

    def test_unsorted_shifts_still_yield_the_right_due_time(self):
        shifts = (shift("14:00", "22:00"), shift("06:00", "14:00"))
        self.assertEqual(moment_after(shifts, IST, at(7, 5), 60, at(8, 0)), at(7, 6, 1))


class TimezoneTests(SimpleTestCase):
    def test_storage_is_utc_and_evaluation_is_plant_local(self):
        last = datetime(2026, 12, 7, 2, 30, tzinfo=ZoneInfo("UTC"))  # 08:00 IST
        self.assertEqual(active_seconds(DAY, IST, last, last + timedelta(minutes=2)), 120)
        self.assertEqual(active_seconds(DAY, NEW_YORK, last, last + timedelta(minutes=2)), 0)

    def test_overnight_shift_over_dst_fall_back_lasts_nine_real_hours(self):
        night = (shift("22:00", "06:00"),)
        start = datetime(2026, 10, 31, 21, tzinfo=NEW_YORK)
        end = datetime(2026, 11, 1, 7, tzinfo=NEW_YORK)
        self.assertEqual(active_seconds(night, NEW_YORK, start, end), 9 * 3600)

    def test_overnight_shift_over_dst_spring_forward_lasts_seven_real_hours(self):
        night = (shift("22:00", "06:00"),)
        start = datetime(2026, 3, 7, 21, tzinfo=NEW_YORK)
        end = datetime(2026, 3, 8, 7, tzinfo=NEW_YORK)
        self.assertEqual(active_seconds(night, NEW_YORK, start, end), 7 * 3600)
        due = moment_after(night, NEW_YORK, start, 4 * 3600, end)
        self.assertEqual(due, datetime(2026, 3, 8, 3, tzinfo=NEW_YORK))


class ScheduleValidationTests(SimpleTestCase):
    def payload(self, start="08:00", end="17:00", days=(1, 2, 3, 4, 5), breaks=(), **extra):
        return {
            "name": extra.pop("name", "Day"), "start_time": start, "end_time": end, "working_days": list(days),
            "breaks": [
                {"name": f"B{i}", "start_time": item[0], "end_time": item[1], **(item[2] if len(item) > 2 else {})}
                for i, item in enumerate(breaks)
            ],
            **extra,
        }

    def errors(self, shifts):
        with self.assertRaises(ScheduleError) as caught:
            parse_shifts(shifts)
        return " ".join(caught.exception.messages)

    def test_valid_schedule_with_overnight_shift_and_breaks(self):
        cleaned = parse_shifts([
            self.payload("08:00", "17:00", breaks=[("13:00", "13:30"), ("16:00", "16:15")]),
            self.payload("17:00", "01:00", name="Evening"),
            self.payload("01:00", "08:00", name="Night", breaks=[("03:00", "03:30")]),
        ])
        self.assertEqual(len(cleaned), 3)
        self.assertEqual(cleaned[0]["working_days"], 0b11111)
        self.assertEqual(len(cleaned[0]["breaks"]), 2)

    def test_shift_ending_at_midnight_is_valid(self):
        self.assertEqual(len(parse_shifts([self.payload("16:00", "00:00", breaks=[("23:30", "00:00")])])), 1)

    def test_overlapping_shifts_are_rejected(self):
        message = self.errors([self.payload("08:00", "17:00"), self.payload("16:00", "20:00", name="Late")])
        self.assertIn("must not overlap", message)

    def test_overnight_shift_overlapping_next_morning_is_rejected(self):
        message = self.errors([self.payload("22:00", "06:00", days=[1]), self.payload("05:00", "13:00", days=[2])])
        self.assertIn("must not overlap", message)

    def test_sunday_night_overlapping_monday_morning_is_rejected(self):
        message = self.errors([self.payload("22:00", "06:00", days=[7]), self.payload("05:00", "13:00", days=[1])])
        self.assertIn("must not overlap", message)

    def test_same_hours_on_different_days_do_not_overlap(self):
        self.assertEqual(len(parse_shifts([self.payload(days=[1, 2]), self.payload(days=[3], name="Wed")])), 2)

    def test_disabled_shift_may_overlap(self):
        shifts = [self.payload(), self.payload("16:00", "20:00", name="Spare", is_enabled=False)]
        self.assertEqual(len(parse_shifts(shifts)), 2)

    def test_break_outside_its_shift_is_rejected(self):
        self.assertIn("inside its shift", self.errors([self.payload(breaks=[("16:30", "17:30")])]))
        self.assertIn("inside its shift", self.errors([self.payload("22:00", "06:00", breaks=[("06:30", "07:00")])]))

    def test_overlapping_breaks_are_rejected(self):
        message = self.errors([self.payload(breaks=[("13:00", "13:30"), ("13:15", "13:45")])])
        self.assertIn("breaks must not overlap", message)

    def test_disabled_break_may_overlap(self):
        shifts = [self.payload(breaks=[("13:00", "13:30"), ("13:15", "13:45", {"is_enabled": False})])]
        self.assertEqual(len(parse_shifts(shifts)[0]["breaks"]), 2)

    def test_invalid_fields_are_reported(self):
        message = self.errors([
            {"name": "", "start_time": "8:00", "end_time": "25:00", "working_days": [0, 8], "is_enabled": "yes"},
        ])
        for fragment in ("name", "start_time", "end_time", "working_days", "is_enabled"):
            self.assertIn(fragment, message)
        self.assertIn("working_days", self.errors([self.payload(days=[])]))
        self.assertIn("working_days", self.errors([self.payload(days=[True])]))
        self.assertIn("list", self.errors("not a list"))
        self.assertIn("inside its shift", self.errors([self.payload(breaks=[("10:00", "10:00")])]))
