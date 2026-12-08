import secrets
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import ProductionLine, Role, UserProfile

ROLE_ORDER = ["PLANT_HEAD", "PRODUCTION_HEAD", "HOD_MANAGER", "LINE_HEAD", "MAINTENANCE"]
ROLE_LABELS = {
    "PLANT_HEAD": "Plant Head",
    "PRODUCTION_HEAD": "Production Head",
    "HOD_MANAGER": "HOD / Manager",
    "LINE_HEAD": "Line Head",
    "MAINTENANCE": "Maintenance",
}


def profile_for(user):
    try:
        return user.profile
    except UserProfile.DoesNotExist:
        return None


def allowed_lines(user, profile):
    if user.is_superuser:
        return ProductionLine.objects.filter(is_active=True, plant__is_active=True)
    if not profile:
        return ProductionLine.objects.none()
    return profile.assigned_lines.filter(is_active=True, plant__is_active=True)


class UserManagementView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = profile_for(request.user)
        if not request.user.is_superuser and not profile:
            return Response({"detail": "Your account has no management role assigned."}, status=403)
        if request.user.is_superuser:
            profiles = UserProfile.objects.select_related("user", "role", "manager__user").prefetch_related("assigned_lines")
        else:
            profiles = UserProfile.objects.filter(manager=profile).select_related("user", "role", "manager__user").prefetch_related("assigned_lines")
        users = [{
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
            "lines": [{"id": line.id, "name": line.name, "plant": line.plant.name} for line in item.assigned_lines.all()],
            "line_names": ", ".join(line.name for line in item.assigned_lines.all()),
        } for item in profiles.order_by("user__first_name", "user__last_name")]
        if request.user.is_superuser:
            next_role = "PLANT_HEAD"
        else:
            current = profile.role.code
            next_role = ROLE_ORDER[ROLE_ORDER.index(current) + 1] if current in ROLE_ORDER and ROLE_ORDER.index(current) < len(ROLE_ORDER)-1 else None
        lines = [{"id": line.id, "name": line.name, "plant": line.plant.name} for line in allowed_lines(request.user, profile).select_related("plant").order_by("plant__name", "name")]
        return Response({"users": users, "next_role": next_role, "next_role_label": ROLE_LABELS.get(next_role), "lines": lines, "is_superuser": request.user.is_superuser, "current_user_id": request.user.pk, "roles": [{"code": code, "name": ROLE_LABELS[code]} for code in ROLE_ORDER] if request.user.is_superuser else []})

    def post(self, request):
        profile = profile_for(request.user)
        if not request.user.is_superuser and not profile:
            return Response({"detail": "Your account has no management role assigned."}, status=403)
        if request.user.is_superuser:
            expected_role = None
            role_code = str(request.data.get("role") or "").strip()
            if role_code not in ROLE_ORDER:
                return Response({"detail": "Select one of the five user roles."}, status=400)
        else:
            current = profile.role.code
            expected_role = ROLE_ORDER[ROLE_ORDER.index(current) + 1] if current in ROLE_ORDER and ROLE_ORDER.index(current) < len(ROLE_ORDER)-1 else None
            if not expected_role:
                return Response({"detail": "Your role cannot create additional users."}, status=403)
            role_code = str(request.data.get("role") or expected_role).strip()
            if role_code != expected_role:
                return Response({"detail": f"You can only create {ROLE_LABELS[expected_role]} accounts."}, status=403)
        name = str(request.data.get("name", "")).strip()
        surname = str(request.data.get("surname", "")).strip()
        email = str(request.data.get("email", "")).strip().lower()
        whatsapp = str(request.data.get("whatsapp_number", "")).strip()
        line_ids = request.data.get("line_ids", [])
        if not name or not surname or not email or not whatsapp:
            return Response({"detail": "Name, surname, WhatsApp number and email are required."}, status=400)
        if role_code == "LINE_HEAD":
            if not isinstance(line_ids, list) or not line_ids:
                return Response({"detail": "Select at least one assigned production line for a Line Head."}, status=400)
        elif "line_ids" in request.data and line_ids not in ([], None):
            return Response({"detail": "Production lines can only be assigned to Line Head accounts."}, status=400)
        else:
            line_ids = []
        User = get_user_model()
        if User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            return Response({"detail": "An account with this email already exists."}, status=400)
        selected = ProductionLine.objects.filter(id__in=line_ids, is_active=True, plant__is_active=True)
        if selected.count() != len(set(line_ids)):
            return Response({"detail": "One or more selected production lines are invalid."}, status=400)
        permitted = allowed_lines(request.user, profile)
        if not request.user.is_superuser and not set(selected.values_list("id", flat=True)).issubset(set(permitted.values_list("id", flat=True))):
            return Response({"detail": "You cannot assign users outside your production-line scope."}, status=403)
        password = secrets.token_urlsafe(12)
        with transaction.atomic():
            user = User.objects.create_user(username=email, email=email, password=password, first_name=name, last_name=surname)
            role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": ROLE_LABELS[role_code]})
            created_profile = UserProfile.objects.create(user=user, role=role, manager=profile, whatsapp_number=whatsapp)
            if role_code == "LINE_HEAD":
                created_profile.assigned_lines.set(selected)
        return Response({"id": user.pk, "email": email, "initial_password": password, "role": role_code, "detail": "Account created. Share the initial password securely; it is shown only once."}, status=201)

    def patch(self, request, user_id):
        profile = profile_for(request.user)
        try:
            target = UserProfile.objects.select_related("user", "role", "manager").get(user_id=user_id)
        except UserProfile.DoesNotExist:
            return Response({"detail": "User not found."}, status=404)
        if not request.user.is_superuser and target.manager_id != profile.id:
            return Response({"detail": "You can update only users created directly under your account."}, status=403)
        if target.user.is_superuser and not request.user.is_superuser:
            return Response({"detail": "Only a superuser can modify a superuser account."}, status=403)
        user = target.user
        for key, field in (("name", "first_name"), ("surname", "last_name"), ("email", "email")):
            if key in request.data:
                value = str(request.data[key]).strip()
                if not value:
                    return Response({"detail": f"{key} cannot be empty."}, status=400)
                setattr(user, field, value)
                if key == "email":
                    user.username = value.lower()
        if "whatsapp_number" in request.data:
            target.whatsapp_number = str(request.data["whatsapp_number"]).strip()
        if "is_active" in request.data:
            active_value = request.data["is_active"]
            if not isinstance(active_value, bool):
                return Response({"detail": "is_active must be a boolean."}, status=400)
            if user.pk == request.user.pk and not active_value:
                return Response({"detail": "You cannot deactivate the account currently in use."}, status=400)
            user.is_active = active_value
        if "role" in request.data:
            if not request.user.is_superuser:
                return Response({"detail": "Only a superuser can change user roles."}, status=403)
            role_code = str(request.data["role"]).strip()
            if role_code not in ROLE_ORDER:
                return Response({"detail": "Invalid user role."}, status=400)
            role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": ROLE_LABELS[role_code]})
            target.role = role
            if role_code != "LINE_HEAD":
                target.assigned_lines.clear()
        if "line_ids" in request.data:
            if not request.user.is_superuser:
                return Response({"detail": "Only a superuser can change assigned production lines."}, status=403)
            line_ids = request.data["line_ids"]
            if not isinstance(line_ids, list):
                return Response({"detail": "line_ids must be a list."}, status=400)
            effective_role = str(request.data.get("role") or target.role.code).strip()
            if effective_role != "LINE_HEAD":
                if line_ids:
                    return Response({"detail": "Production lines can only be assigned to Line Head accounts."}, status=400)
                target.assigned_lines.clear()
            else:
                if not line_ids:
                    return Response({"detail": "Select at least one assigned production line for a Line Head."}, status=400)
                selected = ProductionLine.objects.filter(id__in=line_ids, is_active=True, plant__is_active=True)
                if selected.count() != len(set(line_ids)):
                    return Response({"detail": "One or more selected production lines are invalid."}, status=400)
                target.assigned_lines.set(selected)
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
        user.delete()
        return Response({"detail": "User account permanently deleted."})
