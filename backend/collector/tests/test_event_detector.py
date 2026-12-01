from django.test import SimpleTestCase

from collector.services.event_detector import ProductionEventDetector


class ProductionEventDetectorTests(SimpleTestCase):

    def setUp(self):
        self.detector = ProductionEventDetector(
            active_values=[1, 2],
            rearm_value=0,
            result_mapping={
                0: "NOTHING",
                1: "PASS",
                2: "FAIL",
                3: "IN_PROGRESS",
            },
        )

    def test_initial_active_value_is_ignored_until_zero(self):
        self.assertIsNone(self.detector.observe(1))
        self.assertIsNone(self.detector.observe(1))

    def test_zero_arms_detector(self):
        self.assertIsNone(self.detector.observe(0))
        self.assertTrue(self.detector.armed)

    def test_pass_generates_exactly_one_event(self):
        self.detector.observe(0)

        event = self.detector.observe(1)

        self.assertIsNotNone(event)
        self.assertEqual(event.result, "PASS")
        self.assertEqual(event.raw_value, 1)

        self.assertIsNone(self.detector.observe(1))
        self.assertIsNone(self.detector.observe(1))

    def test_fail_generates_exactly_one_event(self):
        self.detector.observe(0)

        event = self.detector.observe(2)

        self.assertIsNotNone(event)
        self.assertEqual(event.result, "FAIL")
        self.assertEqual(event.raw_value, 2)

        self.assertIsNone(self.detector.observe(2))

    def test_in_progress_does_not_generate_event(self):
        self.detector.observe(0)

        self.assertIsNone(self.detector.observe(3))
        self.assertTrue(self.detector.armed)

    def test_rearm_requires_zero_after_event(self):
        self.detector.observe(0)

        first_event = self.detector.observe(1)
        self.assertEqual(first_event.result, "PASS")

        self.assertIsNone(self.detector.observe(2))
        self.assertFalse(self.detector.armed)

        self.detector.observe(0)

        second_event = self.detector.observe(2)
        self.assertEqual(second_event.result, "FAIL")

    def test_separate_detectors_have_independent_state(self):
        second_detector = ProductionEventDetector(
            active_values=[1, 2],
            rearm_value=0,
        )

        self.detector.observe(0)

        self.assertIsNotNone(self.detector.observe(1))
        self.assertIsNone(second_detector.observe(1))

    def test_invalid_values_are_rejected(self):
        with self.assertRaises(TypeError):
            self.detector.observe(True)

        with self.assertRaises(ValueError):
            self.detector.observe(40000)
