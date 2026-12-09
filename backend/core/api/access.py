"""Role hierarchy and row-level scope helpers.

Authorization is evaluated on every API request. Frontend visibility is only
a convenience and is never treated as an access-control boundary.
"""
from core.models import Plant, ProductionLine, Station, UserProfile
from core.services import analytics

PLANT_SCOPED_ROLES = {"PLANT_HEAD", "PRODUCTION_HEAD"}
LINE_SCOPED_ROLES = {"HOD_MANAGER", "LINE_HEAD", "MAINTENANCE"}

ROLE_LABELS = {
    "PLANT_HEAD": "Plant Head",
    "PRODUCTION_HEAD": "Production Head",
    "HOD_MANAGER": "HOD / Manager",
    "LINE_HEAD": "Line Head",
    "MAINTENANCE": "Maintenance",
}

CHILD_ROLES = {
    "PLANT_HEAD": ("PRODUCTION_HEAD",),
    "PRODUCTION_HEAD": ("HOD_MANAGER",),
    "HOD_MANAGER": ("LINE_HEAD", "MAINTENANCE"),
    "LINE_HEAD": (),
    "MAINTENANCE": (),
}

SCHEDULE_EDIT_ROLES = {"PLANT_HEAD", "PRODUCTION_HEAD", "HOD_MANAGER"}
MAINTENANCE_EDIT_ROLES = {"PLANT_HEAD", "PRODUCTION_HEAD", "HOD_MANAGER", "MAINTENANCE"}


def profile_for(user):
    if not user or not user.is_authenticated or user.is_superuser:
        return None
    try:
        return user.profile
    except UserProfile.DoesNotExist:
        return None


def role_code_for(user):
    profile = profile_for(user)
    return profile.role.code if profile else None


def allowed_plant_queryset(user):
    active = Plant.objects.filter(is_active=True)
    if user.is_superuser:
        return active
    profile = profile_for(user)
    if not profile:
        return active.none()
    if profile.role.code in PLANT_SCOPED_ROLES:
        return active.filter(pk__in=profile.assigned_plants.values("pk"))
    return active.filter(lines__in=profile.assigned_lines.all()).distinct()


def allowed_line_queryset(user):
    active = ProductionLine.objects.filter(is_active=True, plant__is_active=True)
    if user.is_superuser:
        return active
    profile = profile_for(user)
    if not profile:
        return active.none()
    if profile.role.code in PLANT_SCOPED_ROLES:
        return active.filter(plant__in=profile.assigned_plants.filter(is_active=True))
    return active.filter(pk__in=profile.assigned_lines.values("pk"))


def can_access_line(user, line):
    if user.is_superuser:
        return True
    return allowed_line_queryset(user).filter(pk=getattr(line, "pk", line)).exists()


def can_access_station(user, station):
    if user.is_superuser:
        return True
    line_id = getattr(station, "production_line_id", None)
    return bool(line_id and allowed_line_queryset(user).filter(pk=line_id).exists())


def can_edit_schedule(user):
    return bool(
        user.is_authenticated
        and (user.is_superuser or role_code_for(user) in SCHEDULE_EDIT_ROLES)
    )


def can_edit_maintenance(user):
    return bool(
        user.is_authenticated
        and (user.is_superuser or role_code_for(user) in MAINTENANCE_EDIT_ROLES)
    )


def child_roles_for(user):
    if user.is_superuser:
        return ("PLANT_HEAD",)
    profile = profile_for(user)
    return CHILD_ROLES.get(profile.role.code, ()) if profile else ()


def resolve_dashboard_scope(user, params):
    """Resolve a requested dashboard scope and reject any out-of-scope ID."""
    scope = analytics.resolve_scope(params)
    if user.is_superuser:
        return scope

    profile = profile_for(user)
    if not profile:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("Your account has no assigned access scope.")

    allowed_lines = allowed_line_queryset(user)
    allowed_ids = set(allowed_lines.values_list("pk", flat=True))
    if not allowed_ids:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("No active production lines are assigned to your account.")

    if scope.station and scope.station.production_line_id not in allowed_ids:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("You do not have access to this station.")
    if scope.line and scope.line.pk not in allowed_ids:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied("You do not have access to this production line.")
    if scope.plant:
        if profile.role.code not in PLANT_SCOPED_ROLES:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Your role is assigned to specific production lines, not an entire plant.")
        if not profile.assigned_plants.filter(pk=scope.plant.pk, is_active=True).exists():
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("You do not have access to this plant.")
        if not allowed_lines.filter(plant=scope.plant).exists():
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("The selected plant has no active production lines in your scope.")

    if scope.level == "all":
        if profile.role.code in PLANT_SCOPED_ROLES:
            plants = allowed_plant_queryset(user)
            if plants.count() == 1:
                scope = analytics.Scope(plant=plants.first())
            else:
                from core.services.analytics import AnalyticsRequestError
                raise AnalyticsRequestError("Select one of your assigned plants to view its dashboard.")
        elif allowed_lines.count() == 1:
            scope = analytics.Scope(line=allowed_lines.select_related("plant").first())
        else:
            from core.services.analytics import AnalyticsRequestError
            raise AnalyticsRequestError("Select one of your assigned production lines to view its dashboard.")

    return scope
