from django.test import SimpleTestCase

from collector.services.event_detector import ProductionEventDetector


class ProductionEventDetectorTests(SimpleTestCase):
    def setUp(self):
        self.detector = ProductionEventDetector(
            active_values=[1, 2],
            rearm_value=0,
            processing_value=3,
            result_mapping={0: "IDLE", 1: "PASS", 2: "FAIL", 3: "PROCESSING"},
        )

    def test_initial_result_is_ignored_until_idle_then_direct_result_is_accepted(self):
        self.assertIsNone(self.detector.observe(1))
        self.assertIsNone(self.detector.observe(0))
        event = self.detector.observe(1)
        assert event is not None
        self.assertEqual((event.result, event.raw_value), ("PASS", 1))
        self.assertIsNone(event.cycle_time_seconds)
        self.assertIsNone(event.cycle_started_at)

    def test_fail_event_is_generated_after_processing(self):
        self.detector.observe(0)
        self.detector.observe(3, observed_monotonic=10.0)
        event = self.detector.observe(2, observed_monotonic=22.5)
        assert event is not None
        self.assertEqual((event.result, event.raw_value), ("FAIL", 2))
        self.assertEqual(event.cycle_time_seconds, 12.5)

    def test_idle_resets_an_incomplete_cycle_and_rearms(self):
        self.detector.observe(0)
        self.detector.observe(3, observed_monotonic=10.0)
        self.assertIsNone(self.detector.observe(0))
        event = self.detector.observe(1)
        assert event is not None
        self.assertEqual(event.result, "PASS")
        self.assertIsNone(event.cycle_time_seconds)

    def test_processing_alone_does_not_generate_event(self):
        self.assertIsNone(self.detector.observe(3))
        self.assertIsNone(self.detector.observe(1))
        self.detector.observe(0)
        self.assertIsNone(self.detector.observe(3))

    def test_next_cycle_requires_a_new_idle_value(self):
        self.detector.observe(0)
        event = self.detector.observe(1)
        assert event is not None
        self.assertEqual(event.result, "PASS")
        self.assertIsNone(self.detector.observe(3))
        self.assertIsNone(self.detector.observe(2))
        self.detector.observe(0)
        event = self.detector.observe(2)
        assert event is not None
        self.assertEqual(event.result, "FAIL")

    def test_repeated_final_value_does_not_generate_duplicates(self):
        self.detector.observe(0)
        self.detector.observe(3)
        event = self.detector.observe(1)
        assert event is not None
        self.assertEqual(event.result, "PASS")
        self.assertIsNone(self.detector.observe(1))
        self.assertIsNone(self.detector.observe(1))

    def test_separate_detectors_have_independent_states(self):
        second = ProductionEventDetector(active_values=[1, 2], rearm_value=0, processing_value=3)
        self.detector.observe(0)
        event = self.detector.observe(1)
        assert event is not None
        self.assertEqual(event.result, "PASS")
        self.assertIsNone(second.observe(1))

    def test_invalid_values_are_rejected(self):
        with self.assertRaises(TypeError):
            self.detector.observe(True)
        with self.assertRaises(ValueError):
            self.detector.observe(40000)
