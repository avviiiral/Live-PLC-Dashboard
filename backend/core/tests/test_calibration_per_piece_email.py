from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import LineCalibrationEmailLog, Role, UserProfile
from core.services.email_monitor import dispatch_calibration_per_piece_emails
from core.tests.factories import make_event, make_station


@override_settings(
    CALIBRATION_PER_PIECE_EMAIL_ENABLED=True,
    CALIBRATION_PER_PIECE_EMAIL_THRESHOLD=1.5,
)
class CalibrationPerPieceEmailTests(TestCase):
    def setUp(self):
        self.station = make_station()
        self.line = self.station.production_line
        role = Role.objects.create(code=Role.Code.LINE_HEAD, name="Line Head")
        user = User.objects.create_user(
            username="assigned-line-head",
            email="line.head@example.com",
            password="test-password",
        )
        profile = UserProfile.objects.create(user=user, role=role)
        profile.assigned_lines.add(self.line)
        self.now = timezone.now()

    def _create_cycles(self, passed, failed):
        for _ in range(passed):
            make_event(self.station, self.now, result="PASS")
        for _ in range(failed):
            make_event(self.station, self.now, result="FAIL")

    @patch("core.services.email_delivery._send", return_value=1)
    def test_sends_once_when_ratio_is_strictly_above_threshold(self, send_email):
        self._create_cycles(passed=2, failed=2)  # 4 / 2 = 2.0

        result = dispatch_calibration_per_piece_emails(now=self.now)

        self.assertEqual(result, {"lines_checked": 1, "deliveries": 1})
        self.assertEqual(send_email.call_count, 1)
        log = LineCalibrationEmailLog.objects.get(production_line=self.line)
        self.assertEqual(log.calibration_per_piece, 2.0)
        self.assertEqual(log.total_cycles, 4)
        self.assertEqual(log.passed_cycles, 2)
        self.assertEqual(log.delivery_status, LineCalibrationEmailLog.Delivery.SENT)

        # The same line and production date must not generate duplicate alerts.
        second_result = dispatch_calibration_per_piece_emails(now=self.now)
        self.assertEqual(second_result, {"lines_checked": 1, "deliveries": 0})
        self.assertEqual(send_email.call_count, 1)

    @patch("core.services.email_delivery._send", return_value=1)
    def test_does_not_send_when_ratio_equals_threshold(self, send_email):
        self._create_cycles(passed=2, failed=1)  # 3 / 2 = 1.5

        result = dispatch_calibration_per_piece_emails(now=self.now)

        self.assertEqual(result, {"lines_checked": 0, "deliveries": 0})
        self.assertEqual(send_email.call_count, 0)
        self.assertFalse(LineCalibrationEmailLog.objects.exists())
