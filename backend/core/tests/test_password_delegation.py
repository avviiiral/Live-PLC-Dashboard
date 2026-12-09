from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Plant, ProductionLine, Role, UserProfile


class DelegatedPasswordResetTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        plant = Plant.objects.create(name="Password Plant")
        line = ProductionLine.objects.create(plant=plant, name="Password Line")
        role_names = {
            "PRODUCTION_HEAD": "Production Head",
            "HOD_MANAGER": "HOD / Manager",
            "LINE_HEAD": "Line Head",
        }

        def account(username, role_code, manager=None, lines=()):
            user = get_user_model().objects.create_user(
                username=username, email=f"{username}@example.com", password="Initial#Password2026",
            )
            role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": role_names[role_code]})
            profile = UserProfile.objects.create(user=user, role=role, manager=manager)
            profile.assigned_lines.set(lines)
            return user, profile

        self.production_head, production_profile = account("password.production", "PRODUCTION_HEAD", lines=[line])
        self.manager, manager_profile = account("password.manager", "HOD_MANAGER", production_profile, [line])
        self.line_head, _ = account("password.linehead", "LINE_HEAD", manager_profile, [line])
        self.sibling, _ = account("password.sibling", "HOD_MANAGER", production_profile, [line])
        self.line = line

    def test_manager_can_reset_descendant_password(self):
        self.client.force_authenticate(self.manager)
        response = self.client.post(
            f"/api/v1/users/{self.line_head.pk}/password/",
            {
                "new_password": "Factory!Password-Reset-2026",
                "confirm_password": "Factory!Password-Reset-2026",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.line_head.refresh_from_db()
        self.assertTrue(self.line_head.check_password("Factory!Password-Reset-2026"))

    def test_manager_cannot_reset_peer_or_parent_password(self):
        self.client.force_authenticate(self.manager)
        response = self.client.post(
            f"/api/v1/users/{self.sibling.pk}/password/",
            {
                "new_password": "Factory!Password-Reset-2026",
                "confirm_password": "Factory!Password-Reset-2026",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

        parent_response = self.client.post(
            f"/api/v1/users/{self.production_head.pk}/password/",
            {
                "new_password": "Factory!Password-Reset-2026",
                "confirm_password": "Factory!Password-Reset-2026",
            },
            format="json",
        )
        self.assertEqual(parent_response.status_code, 403)

    def test_superuser_can_reset_account_without_user_profile(self):
        admin = get_user_model().objects.create_superuser(
            username="password.admin", email="password.admin@example.com", password="Initial#Password2026",
        )
        target = get_user_model().objects.create_user(
            username="profileless", email="profileless@example.com", password="Initial#Password2026",
        )
        self.client.force_authenticate(admin)
        response = self.client.post(
            f"/api/v1/users/{target.pk}/password/",
            {
                "new_password": "Factory!Password-Reset-2026",
                "confirm_password": "Factory!Password-Reset-2026",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        target.refresh_from_db()
        self.assertTrue(target.check_password("Factory!Password-Reset-2026"))

    def test_invalid_password_returns_actionable_validation_detail(self):
        self.client.force_authenticate(self.manager)
        response = self.client.post(
            f"/api/v1/users/{self.line_head.pk}/password/",
            {"new_password": "short", "confirm_password": "short"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.data.get("detail"))
