from django.contrib.auth.models import User
from rest_framework.test import APIClient, APITestCase

from core.models import (
    Plant, ProductionLine, Role, Station, UserProfile,
    StationMaintenanceInterval,
)


def api(path):
    return f"/api/v1/{path.lstrip('/')}"


def make_user_with_role(username, role_code, lines=(), manager=None):
    user = User.objects.create_user(
        username=username, email=f"{username}@example.com", password="OldPassword#2026",
    )
    role_names = {
        "PLANT_HEAD": "Plant Head",
        "PRODUCTION_HEAD": "Production Head",
        "HOD_MANAGER": "HOD / Manager",
        "LINE_HEAD": "Line Head",
        "MAINTENANCE": "Maintenance",
    }
    role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": role_names[role_code]})
    profile = UserProfile.objects.create(user=user, role=role, manager=manager)
    profile.assigned_lines.set(lines)
    return user, profile


class PasswordChangeAPITests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="password.user", email="password.user@example.com", password="Initial#Password2026",
        )
        self.client = APIClient()
        self.url = api("auth/password/change/")

    def test_user_can_change_own_password_and_keep_authenticated_session(self):
        login = self.client.post(api("auth/login/"), {
            "username": "password.user",
            "password": "Initial#Password2026",
        }, format="json")
        self.assertEqual(login.status_code, 200, login.data)

        response = self.client.post(self.url, {
            "current_password": "Initial#Password2026",
            "new_password": "Manufacturing!Access-2026-Rotate",
            "confirm_password": "Manufacturing!Access-2026-Rotate",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Manufacturing!Access-2026-Rotate"))
        current_user = self.client.get(api("auth/me/"))
        self.assertEqual(current_user.status_code, 200)
        self.assertTrue(current_user.data["authenticated"])

    def test_wrong_current_password_is_rejected(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(self.url, {
            "current_password": "incorrect",
            "new_password": "Manufacturing!Access-2026-Rotate",
            "confirm_password": "Manufacturing!Access-2026-Rotate",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.user.check_password("Manufacturing!Access-2026-Rotate"))

    def test_mismatch_and_invalid_password_are_rejected(self):
        self.client.force_authenticate(self.user)
        mismatch = self.client.post(self.url, {
            "current_password": "Initial#Password2026",
            "new_password": "Manufacturing!Access-2026-Rotate",
            "confirm_password": "Different!Password2026",
        }, format="json")
        self.assertEqual(mismatch.status_code, 400)

        weak = self.client.post(self.url, {
            "current_password": "Initial#Password2026",
            "new_password": "123",
            "confirm_password": "123",
        }, format="json")
        self.assertEqual(weak.status_code, 400)


class UserHierarchyAndPermissionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            username="root", email="root@example.com", password="Root#Password2026",
        )
        cls.plant_one = Plant.objects.create(name="Plant One")
        cls.plant_two = Plant.objects.create(name="Plant Two")
        cls.line_a = ProductionLine.objects.create(plant=cls.plant_one, name="Line A")
        cls.line_b = ProductionLine.objects.create(plant=cls.plant_one, name="Line B")
        cls.other_line = ProductionLine.objects.create(plant=cls.plant_two, name="Other Plant Line")
        cls.station_a = Station.objects.create(production_line=cls.line_a, name="Station A")
        cls.station_b = Station.objects.create(production_line=cls.line_b, name="Station B")

    def setUp(self):
        self.client = APIClient()

    def test_current_user_payload_exposes_role_permissions(self):
        maintenance, _ = make_user_with_role(
            "current.user.maintenance", "MAINTENANCE", [self.line_a],
        )
        self.client.force_authenticate(maintenance)
        response = self.client.get(api("auth/me/"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["role"], "MAINTENANCE")
        self.assertTrue(response.data["can_edit_maintenance"])
        self.assertFalse(response.data["can_edit_schedule"])
        self.assertFalse(response.data["can_manage_users"])

    def test_full_hierarchy_and_allowed_child_roles(self):
        self.client.force_authenticate(self.admin)
        created_plant_head = self.client.post(api("users/"), {
            "name": "Plant", "surname": "Head", "email": "plant.head@example.com",
            "whatsapp_number": "+910000000001", "role": "PLANT_HEAD",
            "plant_ids": [self.plant_one.pk],
        }, format="json")
        self.assertEqual(created_plant_head.status_code, 201, created_plant_head.data)
        plant_head = User.objects.get(email="plant.head@example.com")
        plant_head_profile = UserProfile.objects.get(user=plant_head)
        self.assertEqual(set(plant_head_profile.assigned_lines.values_list("pk", flat=True)),
                         {self.line_a.pk, self.line_b.pk})

        self.client.force_authenticate(plant_head)
        plant_head_list = self.client.get(api("users/"))
        self.assertEqual(plant_head_list.status_code, 200)
        self.assertEqual(
            [item["code"] for item in plant_head_list.data["role_options"]],
            [
                "PLANT_HEAD",
                "PRODUCTION_HEAD",
                "HOD_MANAGER",
                "LINE_HEAD",
                "MAINTENANCE",
            ],
        )
        self.assertEqual([item["id"] for item in plant_head_list.data["plants"]], [self.plant_one.pk])

        out_of_scope_plant = self.client.post(api("users/"), {
            "name": "Out", "surname": "Of Scope", "email": "out.scope@example.com",
            "whatsapp_number": "+910000000003", "role": "PRODUCTION_HEAD",
            "plant_ids": [self.plant_two.pk],
        }, format="json")
        self.assertEqual(out_of_scope_plant.status_code, 403)

        production_head_response = self.client.post(api("users/"), {
            "name": "Production", "surname": "Head", "email": "production.head@example.com",
            "whatsapp_number": "+910000000004", "role": "PRODUCTION_HEAD",
            "plant_ids": [self.plant_one.pk],
        }, format="json")
        self.assertEqual(production_head_response.status_code, 201, production_head_response.data)
        production_head = User.objects.get(email="production.head@example.com")
        production_head_profile = UserProfile.objects.get(user=production_head)
        self.assertEqual(production_head_profile.manager_id, plant_head_profile.pk)

        # A Super User assigning the same plant must resolve the same Plant Head,
        # rather than creating another manager-less top-level account.
        self.client.force_authenticate(self.admin)
        admin_created_production_head = self.client.post(api("users/"), {
            "name": "Second", "surname": "Production Head",
            "email": "second.production.head@example.com",
            "whatsapp_number": "+910000000010", "role": "PRODUCTION_HEAD",
            "plant_ids": [self.plant_one.pk],
        }, format="json")
        self.assertEqual(admin_created_production_head.status_code, 201, admin_created_production_head.data)
        second_production_head = User.objects.get(email="second.production.head@example.com")
        self.assertEqual(
            UserProfile.objects.get(user=second_production_head).manager_id,
            plant_head_profile.pk,
        )

        self.client.force_authenticate(production_head)
        production_head_list = self.client.get(api("users/"))
        self.assertEqual(production_head_list.status_code, 200)

        self.assertEqual(
            [item["code"] for item in production_head_list.data["role_options"]],
            [
                "PRODUCTION_HEAD",
                "HOD_MANAGER",
                "LINE_HEAD",
                "MAINTENANCE",
            ],
        )

        forbidden_plant_head = self.client.post(api("users/"), {
            "name": "Forbidden",
            "surname": "Plant Head",
            "email": "forbidden.plant.head@example.com",
            "whatsapp_number": "+910000000009",
            "role": "PLANT_HEAD",
            "plant_ids": [self.plant_one.pk],
        }, format="json")
        self.assertEqual(forbidden_plant_head.status_code, 403)
        manager_response = self.client.post(api("users/"), {
            "name": "Department", "surname": "Manager", "email": "hod.manager@example.com",
            "whatsapp_number": "+910000000005", "role": "HOD_MANAGER",
        }, format="json")
        self.assertEqual(manager_response.status_code, 201, manager_response.data)
        manager = User.objects.get(email="hod.manager@example.com")
        manager_profile = UserProfile.objects.get(user=manager)
        self.assertEqual(set(manager_profile.assigned_lines.values_list("pk", flat=True)), {self.line_a.pk, self.line_b.pk})
        self.assertEqual(manager_profile.manager_id, UserProfile.objects.get(user=production_head).pk)

        # If several Production Heads are active for the same plant, a
        # Production Head creating an HOD still assigns the HOD to itself.
        self.client.force_authenticate(self.admin)
        additional_ph = User.objects.create_user(
            username="another.production.head@example.com",
            email="another.production.head@example.com",
            password="OldPassword#2026",
        )
        ph_role = Role.objects.get(code="PRODUCTION_HEAD")
        additional_ph_profile = UserProfile.objects.create(
            user=additional_ph, role=ph_role, manager=plant_head_profile,
        )
        additional_ph_profile.assigned_lines.set([self.line_a, self.line_b])

        self.client.force_authenticate(production_head)
        second_manager_response = self.client.post(api("users/"), {
            "name": "Second", "surname": "Department Manager",
            "email": "second.hod.manager@example.com",
            "whatsapp_number": "+910000000011", "role": "HOD_MANAGER",
        }, format="json")
        self.assertEqual(second_manager_response.status_code, 201, second_manager_response.data)
        second_manager = User.objects.get(email="second.hod.manager@example.com")
        self.assertEqual(
            UserProfile.objects.get(user=second_manager).manager_id,
            production_head_profile.pk,
        )

        self.client.force_authenticate(manager)
        self.assertEqual(
            {item["code"] for item in self.client.get(api("users/")).data["role_options"]},
            {"LINE_HEAD", "MAINTENANCE"},
        )
        line_head = self.client.post(api("users/"), {
            "name": "Line", "surname": "Head", "email": "line.head@example.com",
            "whatsapp_number": "+910000000006", "role": "LINE_HEAD",
            "line_ids": [self.line_a.pk],
        }, format="json")
        maintenance = self.client.post(api("users/"), {
            "name": "Maintenance", "surname": "Engineer", "email": "maintenance@example.com",
            "whatsapp_number": "+910000000007", "role": "MAINTENANCE",
            "line_ids": [self.line_a.pk],
        }, format="json")
        self.assertEqual(line_head.status_code, 201, line_head.data)
        self.assertEqual(maintenance.status_code, 201, maintenance.data)
        line_head_profile = UserProfile.objects.get(user__email="line.head@example.com")
        maintenance_profile = UserProfile.objects.get(user__email="maintenance@example.com")
        self.assertEqual(line_head_profile.manager_id, manager_profile.pk)
        self.assertEqual(maintenance_profile.manager_id, manager_profile.pk)
        # Maintenance does not receive an individually assigned line. It
        # inherits every active line in the manager's authorized plant scope.
        self.assertEqual(
            set(maintenance_profile.assigned_lines.values_list("pk", flat=True)),
            {self.line_a.pk, self.line_b.pk},
        )

        outside_line = self.client.post(api("users/"), {
            "name": "Outside", "surname": "Line", "email": "outside.line@example.com",
            "whatsapp_number": "+910000000008", "role": "MAINTENANCE",
            "line_ids": [self.other_line.pk],
        }, format="json")
        self.assertEqual(outside_line.status_code, 403)

    def test_dashboard_hierarchy_and_queries_are_restricted_to_assigned_lines(self):
        manager, _ = make_user_with_role("line.scope.manager", "HOD_MANAGER", [self.line_a])
        self.client.force_authenticate(manager)

        hierarchy = self.client.get(api("dashboard/hierarchy/"))
        self.assertEqual(hierarchy.status_code, 200)
        self.assertEqual(hierarchy.data["scope_level"], "plant")
        self.assertEqual(len(hierarchy.data["plants"]), 1)
        self.assertEqual(
            {line["id"] for line in hierarchy.data["plants"][0]["lines"]},
            {self.line_a.pk, self.line_b.pk},
        )

        allowed = self.client.get(api("dashboard/summary/"), {
            "line_id": self.line_a.pk, "date_from": "2026-12-09",
        })
        self.assertEqual(allowed.status_code, 200, allowed.data)

        second_line = self.client.get(api("dashboard/summary/"), {
            "line_id": self.line_b.pk, "date_from": "2026-12-09",
        })
        self.assertEqual(second_line.status_code, 200, second_line.data)

        plant_wide = self.client.get(api("dashboard/summary/"), {
            "plant_id": self.plant_one.pk, "date_from": "2026-12-09",
        })
        self.assertEqual(plant_wide.status_code, 200, plant_wide.data)

    def test_hierarchy_selectors_are_scoped_and_configuration_writes_stay_superuser_only(self):
        manager, _ = make_user_with_role("hierarchy.reader", "HOD_MANAGER", [self.line_a])
        self.client.force_authenticate(manager)

        plants = self.client.get(api("config/plants/"))
        self.assertEqual(plants.status_code, 200, plants.data)
        self.assertEqual([item["id"] for item in plants.data], [self.plant_one.pk])

        lines = self.client.get(api("config/lines/"), {"plant_id": self.plant_one.pk})
        self.assertEqual(lines.status_code, 200, lines.data)
        self.assertEqual({item["id"] for item in lines.data}, {self.line_a.pk, self.line_b.pk})

        stations = self.client.get(api("config/stations/"), {"line_id": self.line_a.pk})
        self.assertEqual(stations.status_code, 200, stations.data)
        self.assertEqual([item["id"] for item in stations.data], [self.station_a.pk])

        outside_plant = self.client.get(api("config/lines/"), {"plant_id": self.plant_two.pk})
        self.assertEqual(outside_plant.status_code, 403)
        outside_line = self.client.get(api("config/stations/"), {"line_id": self.other_line.pk})
        self.assertEqual(outside_line.status_code, 403)

        create_plant = self.client.post(api("config/plants/"), {"name": "Forbidden Plant"}, format="json")
        self.assertEqual(create_plant.status_code, 403)

    def test_role_permissions_for_schedules_and_maintenance(self):
        manager, _ = make_user_with_role("schedule.manager", "HOD_MANAGER", [self.line_a])
        line_head, _ = make_user_with_role("schedule.linehead", "LINE_HEAD", [self.line_a])
        maintenance, _ = make_user_with_role("schedule.maintenance", "MAINTENANCE", [self.line_a])

        schedule_url = api(f"config/lines/{self.line_a.pk}/production-schedule/")
        maintenance_url = api("dashboard/station-maintenance/")
        schedule_payload = {"default_ideal_cycle_time_seconds": 11, "shifts": []}

        self.client.force_authenticate(manager)
        schedule_update = self.client.put(schedule_url, schedule_payload, format="json")
        self.assertEqual(schedule_update.status_code, 200, schedule_update.data)

        self.client.force_authenticate(line_head)
        schedule_read = self.client.get(schedule_url)
        self.assertEqual(schedule_read.status_code, 200, schedule_read.data)
        schedule_denied = self.client.put(schedule_url, schedule_payload, format="json")
        self.assertEqual(schedule_denied.status_code, 403)
        maintenance_denied = self.client.post(maintenance_url, {
            "station_id": self.station_a.pk, "under_maintenance": True,
        }, format="json")
        self.assertEqual(maintenance_denied.status_code, 403)

        self.client.force_authenticate(maintenance)
        maintenance_allowed = self.client.post(maintenance_url, {
            "station_id": self.station_a.pk, "under_maintenance": True,
        }, format="json")
        self.assertEqual(maintenance_allowed.status_code, 200, maintenance_allowed.data)
        self.assertTrue(StationMaintenanceInterval.objects.filter(
            station=self.station_a, ended_at__isnull=True,
        ).exists())

        out_of_scope = self.client.post(maintenance_url, {
            "station_id": self.station_b.pk, "under_maintenance": True,
        }, format="json")
        self.assertEqual(out_of_scope.status_code, 403)

        maintenance_schedule_write = self.client.put(schedule_url, schedule_payload, format="json")
        self.assertEqual(maintenance_schedule_write.status_code, 403)

    def test_only_superuser_can_change_roles_and_parent_deletion_cannot_orphan_children(self):
        plant_head, plant_head_profile = make_user_with_role(
            "root.planthead", "PLANT_HEAD", [self.line_a, self.line_b],
        )
        production_head, _ = make_user_with_role(
            "root.productionhead", "PRODUCTION_HEAD", [self.line_a], manager=plant_head_profile,
        )
        self.client.force_authenticate(plant_head)
        forbidden = self.client.patch(api(f"users/{production_head.pk}/"), {
            "role": "HOD_MANAGER", "line_ids": [self.line_a.pk],
        }, format="json")
        self.assertEqual(forbidden.status_code, 403)

        self.client.force_authenticate(self.admin)
        role_change_with_children = self.client.patch(api(f"users/{plant_head.pk}/"), {
            "role": "PRODUCTION_HEAD", "plant_ids": [self.plant_one.pk],
        }, format="json")
        self.assertEqual(role_change_with_children.status_code, 409)

        empty_root, _ = make_user_with_role("root.planthead.empty", "PLANT_HEAD", [self.line_a])
        invalid_root_role = self.client.patch(api(f"users/{empty_root.pk}/"), {
            "role": "PRODUCTION_HEAD", "plant_ids": [self.plant_one.pk],
        }, format="json")
        self.assertEqual(invalid_root_role.status_code, 400)

        delete_parent = self.client.delete(api(f"users/{plant_head.pk}/"))
        self.assertEqual(delete_parent.status_code, 409)
