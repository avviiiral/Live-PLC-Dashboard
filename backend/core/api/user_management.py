import secrets
from typing import TYPE_CHECKING, cast

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api.access import (
    PLANT_SCOPED_ROLES, ROLE_LABELS,
    allowed_line_queryset, allowed_plant_queryset, child_roles_for,
    profile_for,
)
from core.models import ProductionLine, Role, UserProfile

if TYPE_CHECKING:
    # django-stubs types get_user_model() as AbstractBaseUser (only its mypy plugin reads
    # AUTH_USER_MODEL). This module needs AbstractUser fields: names, email, is_superuser.
    from django.contrib.auth.models import AbstractUser


def _role_options(codes):
    return [{"code": code, "name": ROLE_LABELS[code]} for code in codes]


def _clean_id_list(value, field_name):
    if not isinstance(value, list) or not value:
        return None, f"Select at least one {field_name}."
    try:
        ids = [int(item) for item in value]
    except (TypeError, ValueError):
        return None, f"{field_name} must contain valid IDs."
    if any(item <= 0 for item in ids) or len(ids) != len(set(ids)):
        return None, f"{field_name} must contain unique positive IDs."
    return ids, None


def _profile_scope(profile):
    role_code = profile.role.code
    if role_code in PLANT_SCOPED_ROLES:
        plants = list(
            profile.assigned_lines.values("plant_id", "plant__name")
            .distinct().order_by("plant__name")
        )
        return {
            "plants": [{"id": row["plant_id"], "name": row["plant__name"]} for row in plants],
            "lines": [],
            "plant_names": ", ".join(row["plant__name"] for row in plants),
            "line_names": "All lines in assigned plant(s)",
        }
    lines = list(
        profile.assigned_lines.select_related("plant").order_by("plant__name", "name")
    )
    return {
        "plants": [],
        "lines": [{"id": line.pk, "name": line.name, "plant": line.plant.name} for line in lines],
        "plant_names": ", ".join(sorted({line.plant.name for line in lines})),
        "line_names": ", ".join(line.name for line in lines),
    }


def _plant_head_for_plants(plant_ids, exclude_profile_id=None):
    """Resolve the single Plant Head responsible for every selected plant."""
    manager_ids = set()
    for plant_id in plant_ids:
        candidates = UserProfile.objects.filter(
            role__code="PLANT_HEAD",
            assigned_lines__plant_id=plant_id,
            user__is_active=True,
        )
        if exclude_profile_id is not None:
            candidates = candidates.exclude(pk=exclude_profile_id)
        matches = list(candidates.distinct())
        if not matches:
            return None, "Assign a Plant Head to every selected plant before assigning a Production Head."
        if len(matches) > 1:
            return None, "A selected plant has more than one active Plant Head. Resolve the Plant Head assignment first."
        manager_ids.add(matches[0].pk)

    if len(manager_ids) != 1:
        return None, "The selected plants belong to different Plant Heads. A Production Head can report to only one Plant Head."
    return UserProfile.objects.get(pk=manager_ids.pop()), None



def _role_manager_for_plants(plant_ids, role_code, role_label, exclude_profile_id=None):
    """Resolve one active manager of the requested role across all selected plants."""
    manager_ids = set()
    for plant_id in plant_ids:
        candidates = UserProfile.objects.filter(
            role__code=role_code,
            assigned_lines__plant_id=plant_id,
            user__is_active=True,
        )
        if exclude_profile_id is not None:
            candidates = candidates.exclude(pk=exclude_profile_id)
        matches = list(candidates.distinct())
        if not matches:
            return None, f"Assign a {role_label} to every selected plant before assigning this role."
        if len(matches) > 1:
            return None, f"A selected plant has more than one active {role_label}. Resolve the hierarchy first."
        manager_ids.add(matches[0].pk)

    if len(manager_ids) != 1:
        return None, f"The selected plants belong to different {role_label} accounts. A user can report to only one manager."
    return UserProfile.objects.get(pk=manager_ids.pop()), None


class UserManagementView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = profile_for(request.user)
        if not request.user.is_superuser and not profile:
            return Response({"detail": "Your account has no management role assigned."}, status=403)

        if request.user.is_superuser:
            profiles = UserProfile.objects.select_related(
                "user", "role", "manager__user"
            ).prefetch_related("assigned_lines__plant")
        else:
            profiles = UserProfile.objects.filter(manager=profile).select_related(
                "user", "role", "manager__user"
            ).prefetch_related("assigned_lines__plant")

        users = []
        for item in profiles.order_by("user__first_name", "user__last_name"):
            scope = _profile_scope(item)
            users.append({
                "id": item.user_id,
                "name": item.user.first_name,
                "surname": item.user.last_name,
                "email": item.user.email,
                "whatsapp_number": item.whatsapp_number,
                "role": item.role.code,
                "role_label": item.role.name,
                "is_active": item.user.is_active,
                "is_superuser": item.user.is_superuser,
                "manager": item.manager.user.get_full_name() if item.manager_id else None,
                **scope,
            })

        # Password administration is available to the entire reporting
        # subtree, not only direct reports. Super Users can reset every account.
        if request.user.is_superuser:
            reset_users = []
            user_model = cast("type[AbstractUser]", get_user_model())
            for account in user_model.objects.all().order_by("first_name", "last_name", "username"):
                try:
                    account_profile = UserProfile.objects.get(user=account)
                    role_label = account_profile.role.name
                except UserProfile.DoesNotExist:
                    role_label = "Super User" if account.is_superuser else "No role assigned"
                reset_users.append({
                    "id": account.pk,
                    "name": account.get_full_name() or account.get_username(),
                    "email": account.email or account.get_username(),
                    "role_label": role_label,
                    "is_superuser": account.is_superuser,
                })
        else:
            all_profiles = list(UserProfile.objects.select_related("user", "role", "manager"))
            descendant_ids = set()
            frontier = {profile.pk} if profile else set()
            while frontier:
                next_frontier = {
                    item.pk for item in all_profiles
                    if item.manager_id in frontier and item.pk not in descendant_ids
                }
                descendant_ids.update(next_frontier)
                frontier = next_frontier
            reset_users = [{
                "id": item.user_id,
                "name": item.user.get_full_name() or item.user.get_username(),
                "email": item.user.email or item.user.get_username(),
                "role_label": item.role.name,
                "is_superuser": item.user.is_superuser,
            } for item in all_profiles if item.pk in descendant_ids]

        role_options = child_roles_for(request.user)
        plants = [
            {"id": plant.pk, "name": plant.name}
            for plant in allowed_plant_queryset(request.user).order_by("name")
        ]
        lines = [
            {"id": line.pk, "name": line.name, "plant": line.plant.name}
            for line in allowed_line_queryset(request.user).select_related("plant").order_by(
                "plant__name", "name"
            )
        ]
        return Response({
            "users": users,
            "role_options": _role_options(role_options),
            "next_roles": list(role_options),
            "plants": plants,
            "lines": lines,
            "is_superuser": request.user.is_superuser,
            "current_user_id": request.user.pk,
            "can_manage_users": bool(role_options),
            "password_reset_users": reset_users,
        })

    def post(self, request):
        profile = profile_for(request.user)
        if not request.user.is_superuser and not profile:
            return Response({"detail": "Your account has no management role assigned."}, status=403)

        allowed_roles = child_roles_for(request.user)
        role_code = str(request.data.get("role") or (allowed_roles[0] if len(allowed_roles) == 1 else "")).strip()
        if role_code not in allowed_roles:
            return Response({
                "detail": "You are not permitted to create this role. Your role can create only the role types allowed by the access policy."
            }, status=403)

        name = str(request.data.get("name", "")).strip()
        surname = str(request.data.get("surname", "")).strip()
        email = str(request.data.get("email", "")).strip().lower()
        whatsapp = str(request.data.get("whatsapp_number", "")).strip()
        if not name or not surname or not email or not whatsapp:
            return Response({
                "detail": "Name, surname, WhatsApp number and email are required."
            }, status=400)
        try:
            validate_email(email)
        except ValidationError:
            return Response({"detail": "Enter a valid email address."}, status=400)

        User = cast("type[AbstractUser]", get_user_model())
        if User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            return Response({"detail": "An account with this email already exists."}, status=400)

        assignment_lines = ProductionLine.objects.none()
        if role_code == "HOD_MANAGER" and request.user.is_superuser:
            plant_ids, error = _clean_id_list(request.data.get("plant_ids"), "assigned plants")
            if plant_ids is None:
                return Response({"detail": error}, status=400)
            selected_plants = allowed_plant_queryset(request.user).filter(pk__in=plant_ids)
            if selected_plants.count() != len(plant_ids):
                return Response({"detail": "One or more selected plants are unavailable."}, status=400)
            assignment_lines = ProductionLine.objects.filter(
                plant__in=selected_plants, is_active=True, plant__is_active=True
            )
            represented = set(assignment_lines.values_list("plant_id", flat=True).distinct())
            if represented != set(plant_ids):
                return Response({"detail": "Each assigned plant must contain an active production line."}, status=400)
        elif role_code == "HOD_MANAGER":
            assignment_lines = allowed_line_queryset(request.user)
            if not assignment_lines.exists():
                return Response({"detail": "The manager account has no active plant scope to inherit."}, status=400)
        elif role_code in PLANT_SCOPED_ROLES:
            plant_ids, error = _clean_id_list(request.data.get("plant_ids"), "assigned plants")
            if plant_ids is None:
                return Response({"detail": error}, status=400)
            selected_plants = allowed_plant_queryset(request.user).filter(pk__in=plant_ids)
            if selected_plants.count() != len(plant_ids):
                return Response({"detail": "One or more selected plants are outside your access scope."}, status=403)
            assignment_lines = ProductionLine.objects.filter(
                plant__in=selected_plants, is_active=True, plant__is_active=True
            )
            represented_plant_ids = set(assignment_lines.values_list("plant_id", flat=True).distinct())
            if represented_plant_ids != set(plant_ids):
                return Response({
                    "detail": "Each assigned plant must contain at least one active production line."
                }, status=400)
        elif role_code == "MAINTENANCE":
            # Maintenance receives all active lines in its plant scope; users
            # never select individual production lines for this role.
            if request.user.is_superuser:
                plant_ids, error = _clean_id_list(request.data.get("plant_ids"), "assigned plants")
                if plant_ids is None:
                    return Response({"detail": error}, status=400)
                selected_plants = allowed_plant_queryset(request.user).filter(pk__in=plant_ids)
                if selected_plants.count() != len(plant_ids):
                    return Response({"detail": "One or more selected plants are unavailable."}, status=400)
                assignment_lines = ProductionLine.objects.filter(
                    plant__in=selected_plants, is_active=True, plant__is_active=True
                )
                represented = set(assignment_lines.values_list("plant_id", flat=True).distinct())
                if represented != set(plant_ids):
                    return Response({"detail": "Each assigned plant must contain an active production line."}, status=400)
            else:
                allowed_lines = allowed_line_queryset(request.user)
                # The Maintenance form does not assign a specific line: the
                # account inherits the manager's full active plant scope.
                # Still validate legacy/API line_ids when supplied so an
                # out-of-scope line cannot be silently accepted.
                supplied_line_ids = request.data.get("line_ids")
                if supplied_line_ids is not None:
                    line_ids, error = _clean_id_list(supplied_line_ids, "production lines")
                    if line_ids is None:
                        return Response({"detail": error}, status=400)
                    if allowed_lines.filter(pk__in=line_ids).count() != len(line_ids):
                        return Response({
                            "detail": "One or more selected production lines are outside your access scope."
                        }, status=403)
                assignment_lines = allowed_lines
                if not assignment_lines.exists():
                    return Response({"detail": "The manager account has no active plant scope to inherit."}, status=400)
        else:
            line_ids, error = _clean_id_list(request.data.get("line_ids"), "production lines")
            if line_ids is None:
                return Response({"detail": error}, status=400)
            assignment_lines = allowed_line_queryset(request.user).filter(pk__in=line_ids)
            if assignment_lines.count() != len(line_ids):
                return Response({"detail": "One or more selected production lines are outside your access scope."}, status=403)

        manager_profile = profile
        selected_plant_ids = list(
            assignment_lines.values_list("plant_id", flat=True).distinct()
        )
        if role_code == "PRODUCTION_HEAD":
            manager_profile, manager_error = _plant_head_for_plants(selected_plant_ids)
        elif role_code == "HOD_MANAGER":
            # A plant can legitimately have multiple active Production Heads.
            # Resolve to the authenticated Production Head when creating a
            # direct report; a Super User must specify a unique hierarchy
            # before assigning a manager across an ambiguous plant scope.
            if not request.user.is_superuser and profile.role.code == "PRODUCTION_HEAD":
                manager_profile = profile
                manager_error = None
            else:
                manager_profile, manager_error = _role_manager_for_plants(
                    selected_plant_ids, "PRODUCTION_HEAD", "Production Head",
                )
        elif role_code in {"LINE_HEAD", "MAINTENANCE"}:
            # An HOD / Manager creating a Line Head or Maintenance account
            # is the direct reporting manager. Do not re-resolve by plant:
            # multiple HODs can legitimately cover the same plant.
            if not request.user.is_superuser and profile.role.code == "HOD_MANAGER":
                manager_profile = profile
                manager_error = None
            else:
                manager_profile, manager_error = _role_manager_for_plants(
                    selected_plant_ids, "HOD_MANAGER", "HOD / Manager",
                )
        else:
            manager_error = None
        if manager_error:
            return Response({"detail": manager_error}, status=400)

        password = secrets.token_urlsafe(16)
        with transaction.atomic():
            user = User.objects.create_user(
                username=email, email=email, password=password,
                first_name=name, last_name=surname,
            )
            role, _ = Role.objects.get_or_create(
                code=role_code, defaults={"name": ROLE_LABELS[role_code]},
            )
            created_profile = UserProfile.objects.create(
                user=user, role=role, manager=manager_profile, whatsapp_number=whatsapp,
            )
            created_profile.assigned_lines.set(assignment_lines)

        return Response({
            "id": user.pk,
            "email": email,
            "initial_password": password,
            "role": role_code,
            "detail": "Account created. Share the initial password securely; it is shown only once. The user can change it after signing in.",
        }, status=201)

    def patch(self, request, user_id):
        profile = profile_for(request.user)
        try:
            target = UserProfile.objects.select_related(
                "user", "role", "manager__user"
            ).prefetch_related("assigned_lines").get(user_id=user_id)
        except UserProfile.DoesNotExist:
            return Response({"detail": "User not found."}, status=404)

        if not request.user.is_superuser and (not profile or target.manager_id != profile.id):
            return Response({
                "detail": "You can update only users created directly under your account."
            }, status=403)

        user = target.user
        if user.is_superuser and not request.user.is_superuser:
            return Response({"detail": "Only a superuser can modify a superuser account."}, status=403)

        user_fields_changed = False
        for key, field in (("name", "first_name"), ("surname", "last_name"), ("email", "email")):
            if key in request.data:
                value = str(request.data[key]).strip()
                if not value:
                    return Response({"detail": f"{key} cannot be empty."}, status=400)
                if key == "email":
                    value = value.lower()
                    try:
                        validate_email(value)
                    except ValidationError:
                        return Response({"detail": "Enter a valid email address."}, status=400)
                    User = get_user_model()
                    if User.objects.filter(email__iexact=value).exclude(pk=user.pk).exists() or User.objects.filter(
                        username__iexact=value
                    ).exclude(pk=user.pk).exists():
                        return Response({"detail": "An account with this email already exists."}, status=400)
                    user.username = value
                setattr(user, field, value)
                user_fields_changed = True

        if "whatsapp_number" in request.data:
            target.whatsapp_number = str(request.data["whatsapp_number"]).strip()

        if "is_active" in request.data:
            active_value = request.data["is_active"]
            if not isinstance(active_value, bool):
                return Response({"detail": "is_active must be a boolean."}, status=400)
            if user.pk == request.user.pk and not active_value:
                return Response({"detail": "You cannot deactivate the account currently in use."}, status=400)
            user.is_active = active_value
            user_fields_changed = True

        assignment_changed = "role" in request.data or "plant_ids" in request.data or "line_ids" in request.data
        if assignment_changed:
            if not request.user.is_superuser:
                return Response({
                    "detail": "Only a superuser can change a user's role or assigned access scope."
                }, status=403)
            if target.managed_profiles.exists():
                return Response({
                    "detail": "This user manages subordinate accounts. Reassign or remove those accounts before changing this user's role or scope."
                }, status=409)

            role_code = str(request.data.get("role", target.role.code)).strip()
            if role_code not in ROLE_LABELS:
                return Response({"detail": "Invalid user role."}, status=400)

            if target.manager_id:
                parent_user = target.manager.user
                if role_code != "PRODUCTION_HEAD" and role_code not in child_roles_for(parent_user):
                    return Response({
                        "detail": "The selected role is not valid beneath this user's manager."
                    }, status=400)
                parent_plants = allowed_plant_queryset(parent_user)
                parent_lines = allowed_line_queryset(parent_user)
            else:
                # Super Users are the root of the account hierarchy. A
                # manager-less account must therefore remain a Plant Head;
                # Production Heads always report to a Plant Head.
                if role_code != "PLANT_HEAD":
                    return Response({"detail": "A top-level account without a manager must remain a Plant Head."}, status=400)
                parent_plants = allowed_plant_queryset(request.user)
                parent_lines = allowed_line_queryset(request.user)

            role, _ = Role.objects.get_or_create(
                code=role_code, defaults={"name": ROLE_LABELS[role_code]},
            )
            target.role = role

            if role_code == "HOD_MANAGER":
                if "plant_ids" in request.data:
                    plant_ids, error = _clean_id_list(request.data.get("plant_ids"), "assigned plants")
                    if plant_ids is None:
                        return Response({"detail": error}, status=400)
                    selected_plants = parent_plants.filter(pk__in=plant_ids)
                    if selected_plants.count() != len(plant_ids):
                        return Response({"detail": "One or more selected plants are outside the manager's access scope."}, status=403)
                    assignment_lines = ProductionLine.objects.filter(
                        plant__in=selected_plants, is_active=True, plant__is_active=True
                    )
                    represented = set(assignment_lines.values_list("plant_id", flat=True).distinct())
                    if represented != set(plant_ids):
                        return Response({"detail": "Each assigned plant must contain an active production line."}, status=400)
                else:
                    assignment_lines = parent_lines
                if not assignment_lines.exists():
                    return Response({"detail": "The HOD / Manager account has no active plant scope."}, status=400)
                selected_manager, manager_error = _role_manager_for_plants(
                    list(assignment_lines.values_list("plant_id", flat=True).distinct()),
                    "PRODUCTION_HEAD", "Production Head", exclude_profile_id=target.pk,
                )
                if manager_error:
                    return Response({"detail": manager_error}, status=400)
                target.manager = selected_manager
            elif role_code in PLANT_SCOPED_ROLES:
                plant_ids, error = _clean_id_list(request.data.get("plant_ids"), "assigned plants")
                if plant_ids is None:
                    return Response({"detail": error}, status=400)
                selected_plants = parent_plants.filter(pk__in=plant_ids)
                if selected_plants.count() != len(plant_ids):
                    return Response({"detail": "One or more selected plants are outside the manager's access scope."}, status=403)
                assignment_lines = ProductionLine.objects.filter(
                    plant__in=selected_plants, is_active=True, plant__is_active=True
                )
                represented_plant_ids = set(assignment_lines.values_list("plant_id", flat=True).distinct())
                if represented_plant_ids != set(plant_ids):
                    return Response({"detail": "Each assigned plant must contain an active production line."}, status=400)
                if role_code == "PRODUCTION_HEAD":
                    manager_profile, manager_error = _plant_head_for_plants(plant_ids, exclude_profile_id=target.pk)
                    if manager_error:
                        return Response({"detail": manager_error}, status=400)
                    target.manager = manager_profile
            elif role_code == "MAINTENANCE":
                # Maintenance inherits every active line in the selected plant
                # scope; individual production-line assignment is not exposed.
                if "plant_ids" in request.data:
                    plant_ids, error = _clean_id_list(request.data.get("plant_ids"), "assigned plants")
                    if plant_ids is None:
                        return Response({"detail": error}, status=400)
                    selected_plants = parent_plants.filter(pk__in=plant_ids)
                    if selected_plants.count() != len(plant_ids):
                        return Response({"detail": "One or more selected plants are outside the manager's access scope."}, status=403)
                    assignment_lines = ProductionLine.objects.filter(
                        plant__in=selected_plants, is_active=True, plant__is_active=True
                    )
                    represented = set(assignment_lines.values_list("plant_id", flat=True).distinct())
                    if represented != set(plant_ids):
                        return Response({"detail": "Each assigned plant must contain an active production line."}, status=400)
                else:
                    assignment_lines = parent_lines
                if not assignment_lines.exists():
                    return Response({"detail": "The manager account has no active plant scope to inherit."}, status=400)
                manager_profile, manager_error = _role_manager_for_plants(
                    list(assignment_lines.values_list("plant_id", flat=True).distinct()),
                    "HOD_MANAGER", "HOD / Manager", exclude_profile_id=target.pk,
                )
                if manager_error:
                    return Response({"detail": manager_error}, status=400)
                target.manager = manager_profile
            else:
                line_ids, error = _clean_id_list(request.data.get("line_ids"), "production lines")
                if line_ids is None:
                    return Response({"detail": error}, status=400)
                assignment_lines = parent_lines.filter(pk__in=line_ids)
                if assignment_lines.count() != len(line_ids):
                    return Response({"detail": "One or more selected production lines are outside the manager's access scope."}, status=403)
                if role_code == "LINE_HEAD":
                    manager_profile, manager_error = _role_manager_for_plants(
                        list(assignment_lines.values_list("plant_id", flat=True).distinct()),
                        "HOD_MANAGER", "HOD / Manager", exclude_profile_id=target.pk,
                    )
                    if manager_error:
                        return Response({"detail": manager_error}, status=400)
                    target.manager = manager_profile

            target.assigned_lines.set(assignment_lines)

        if user_fields_changed:
            user.save()
        target.save()
        return Response({"detail": "User updated."})

    def delete(self, request, user_id):
        if not request.user.is_superuser:
            return Response({"detail": "Only a superuser can permanently delete user accounts."}, status=403)
        User = get_user_model()
        if request.user.pk == user_id:
            return Response({"detail": "You cannot delete the account currently in use."}, status=400)
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=404)
        if UserProfile.objects.filter(manager__user=user).exists():
            return Response({
                "detail": "This user has subordinate accounts. Reassign or delete those accounts before deleting this user."
            }, status=409)
        user.delete()
        return Response({"detail": "User account permanently deleted."})
