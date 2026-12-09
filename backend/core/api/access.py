"""Role hierarchy and resource-scope authorization helpers."""
from core.models import Plant, ProductionLine, UserProfile
from core.services import analytics

PLANT_SCOPED_ROLES = {"PLANT_HEAD", "PRODUCTION_HEAD", "HOD_MANAGER"}
LINE_SCOPED_ROLES = {"LINE_HEAD", "MAINTENANCE"}

ROLE_LABELS = {
    "PLANT_HEAD": "Plant Head",
    "PRODUCTION_HEAD": "Production Head",
    "HOD_MANAGER": "HOD / Manager",
    "LINE_HEAD": "Line Head",
    "MAINTENANCE": "Maintenance",
}

# Creation permissions intentionally differ from the reporting structure:
# Plant Heads may create any non-superuser role; Production Heads may create
# every role except Plant Head and Super User. HOD / Manager retains its
# operational scope and can create Line Head and Maintenance accounts only.
CHILD_ROLES = {
    "PLANT_HEAD": tuple(ROLE_LABELS),
    "PRODUCTION_HEAD": tuple(code for code in ROLE_LABELS if code != "PLANT_HEAD"),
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


def assigned_plant_queryset(profile):
    """Return plants represented by the assigned-line anchors of a plant role."""
    if not profile:
        return Plant.objects.none()
    return Plant.objects.filter(
        lines__in=profile.assigned_lines.all(),
        is_active=True,
    ).distinct()


def allowed_plant_queryset(user):
    active = Plant.objects.filter(is_active=True)
    if user.is_superuser:
        return active
    profile = profile_for(user)
    if not profile:
        return active.none()
    if profile.role.code in PLANT_SCOPED_ROLES:
        return active.filter(pk__in=assigned_plant_queryset(profile).values("pk"))
    if profile.role.code in LINE_SCOPED_ROLES:
        return active.filter(lines__in=profile.assigned_lines.all()).distinct()
    return active.none()


def allowed_line_queryset(user):
    active = ProductionLine.objects.filter(is_active=True, plant__is_active=True)
    if user.is_superuser:
        return active
    profile = profile_for(user)
    if not profile:
        return active.none()
    if profile.role.code in PLANT_SCOPED_ROLES:
        return active.filter(plant__in=assigned_plant_queryset(profile))
    if profile.role.code in LINE_SCOPED_ROLES:
        return active.filter(pk__in=profile.assigned_lines.values("pk"))
    return active.none()


def can_access_line(user, line):
    if user.is_superuser:
        return True
    line_id = getattr(line, "pk", line)
    return allowed_line_queryset(user).filter(pk=line_id).exists()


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
        return tuple(ROLE_LABELS)
    profile = profile_for(user)
    return CHILD_ROLES.get(profile.role.code, ()) if profile else ()


def resolve_dashboard_scope(user, params):
    """Resolve dashboard filters and reject scopes outside the user's access boundary."""
    scope = analytics.resolve_scope(params)
    if user.is_superuser:
        return scope

    from rest_framework.exceptions import PermissionDenied
    from core.services.analytics import AnalyticsRequestError

    profile = profile_for(user)
    if not profile or profile.role.code not in PLANT_SCOPED_ROLES | LINE_SCOPED_ROLES:
        raise PermissionDenied("Your account has no assigned access scope.")

    allowed_lines = allowed_line_queryset(user)
    if not allowed_lines.exists():
        raise PermissionDenied("No active production lines are assigned to your account.")

    if scope.station and not allowed_lines.filter(pk=scope.station.production_line_id).exists():
        raise PermissionDenied("You do not have access to this station.")
    if scope.line and not allowed_lines.filter(pk=scope.line.pk).exists():
        raise PermissionDenied("You do not have access to this production line.")

    # resolve_scope also populates parent plant/line objects for a line or
    # station selection. Enforce plant-wide permission only when the requested
    # aggregation level is actually the plant level.
    if scope.level == "plant":
        if not allowed_lines.filter(plant=scope.plant).exists():
            raise PermissionDenied("You do not have access to this plant.")
        if profile.role.code not in PLANT_SCOPED_ROLES:
            raise AnalyticsRequestError(
                "Select an assigned production line. Your role does not have plant-wide dashboard access."
            )

    if scope.level == "all":
        if profile.role.code in PLANT_SCOPED_ROLES:
            plants = allowed_plant_queryset(user)
            if plants.count() == 1:
                scope = analytics.Scope(plant=plants.first())
            else:
                raise AnalyticsRequestError("Select one of your assigned plants to view its dashboard.")
        elif allowed_lines.count() == 1:
            scope = analytics.Scope(line=allowed_lines.select_related("plant").first())
        else:
            raise AnalyticsRequestError("Select one of your assigned production lines to view its dashboard.")

    return scope
