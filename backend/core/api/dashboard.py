"""Read-only production analytics endpoints for the dashboard.

Every endpoint requires an authenticated session (or HTTP Basic credentials,
following the project's REST framework defaults). PLC IP addresses and tag
memory addresses are returned only to superusers.
"""
from django.conf import settings
from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.services import analytics
from core.services import machine_state
from core.services import monthly_analytics as analytics_monthly
from core.services import production_inactivity

DEFAULT_RECENT_EVENTS = 20
MAX_RECENT_EVENTS = 100


class DashboardAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def handle_exception(self, exc):
        if isinstance(exc, analytics.AnalyticsRequestError):
            return Response({"detail": str(exc)}, status=400)
        if isinstance(exc, analytics.ScopeNotFound):
            return Response({"detail": str(exc)}, status=404)
        return super().handle_exception(exc)


class DashboardHierarchyView(DashboardAPIView):
    def get(self, request):
        return Response(analytics.hierarchy())


class DashboardSummaryView(DashboardAPIView):
    def get(self, request):
        scope = analytics.resolve_scope(request.query_params)
        period = analytics.resolve_period(request.query_params, require_dates=True)
        return Response(analytics.summary(scope, period))


class DashboardHourlyView(DashboardAPIView):
    def get(self, request):
        scope = analytics.resolve_scope(request.query_params)
        period = analytics.resolve_period(request.query_params, require_dates=True)
        return Response(analytics.hourly(scope, period))


class DashboardMachineUtilizationView(DashboardAPIView):
    def get(self, request):
        scope = analytics.resolve_scope(request.query_params)
        period = analytics.resolve_period(request.query_params, require_dates=True)
        return Response(machine_state.machine_utilization(scope, period))


class DashboardMonthlyProductionView(DashboardAPIView):
    def get(self, request):
        return Response(analytics_monthly.monthly_production(request.query_params))


class DashboardStationLiveView(DashboardAPIView):
    def get(self, request):
        scope = analytics.resolve_scope(request.query_params)
        return Response(analytics.station_live(scope, include_private=request.user.is_superuser))


class DashboardRecentEventsView(DashboardAPIView):
    def get(self, request):
        scope = analytics.resolve_scope(request.query_params)
        period = analytics.resolve_period(request.query_params, require_dates=True)
        raw_limit = request.query_params.get("limit") or DEFAULT_RECENT_EVENTS
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            raise analytics.AnalyticsRequestError("limit must be an integer.")
        if not 1 <= limit <= MAX_RECENT_EVENTS:
            raise analytics.AnalyticsRequestError(f"limit must be between 1 and {MAX_RECENT_EVENTS}.")
        return Response(analytics.recent_events(
            scope, period, limit, include_tag_values=scope.station is not None,
        ))

class DashboardProductionInactivityView(DashboardAPIView):

    def get(self, request):
        scope = analytics.resolve_scope(request.query_params)

        inactivity = production_inactivity.production_inactivity_data(scope)

        return Response({
            "scope": {
                "level": (
                    "station" if scope.station else
                    "line" if scope.line else
                    "plant" if scope.plant else
                    "all"
                )
            },
            "statuses": inactivity["statuses"],
            "alerts": inactivity["alerts"],
            "thresholds": inactivity["thresholds"],
            "generated_at": timezone.now().isoformat(),
        })

class StationMaintenanceView(DashboardAPIView):
    """Record timestamped station maintenance episodes and expose their current state."""

    DURATION_OPTIONS = (15, 30, 45, 60)  # Backward compatibility for older clients.

    def get(self, request):
        from core.models import Station, StationMaintenanceInterval
        from core.services.time_buckets import reporting_timezone

        now = timezone.now()
        tz = reporting_timezone()
        stations = (
            Station.objects.filter(
                is_active=True,
                production_line__is_active=True,
                production_line__plant__is_active=True,
            )
            .select_related("production_line__plant")
            .prefetch_related(
                Prefetch(
                    "maintenance_intervals",
                    queryset=StationMaintenanceInterval.objects.order_by("-started_at", "-id"),
                    to_attr="maintenance_history",
                )
            )
            .order_by("production_line__plant__name", "production_line__name", "name")
        )

        items = []
        for station in stations:
            history = getattr(station, "maintenance_history", [])
            active = next(
                (
                    item for item in history
                    if item.started_at <= now and (item.ended_at is None or item.ended_at > now)
                ),
                None,
            )
            latest = active or (history[0] if history else None)
            started = latest.started_at if latest else station.maintenance_started_at
            ended = latest.ended_at if latest else station.maintenance_until
            active_legacy = bool(
                latest is None
                and station.maintenance_started_at
                and station.maintenance_until
                and station.maintenance_started_at <= now < station.maintenance_until
            )
            items.append({
                "id": station.pk,
                "code": station.station_id,
                "name": station.name,
                "line": station.production_line.name,
                "plant": station.production_line.plant.name,
                "maintenance_active": bool(active or active_legacy),
                "maintenance_started_at": started.isoformat() if started else None,
                "maintenance_started_at_local": started.astimezone(tz).strftime("%Y-%m-%dT%H:%M") if started else None,
                "maintenance_until": ended.isoformat() if ended else None,
                "maintenance_duration_minutes": (
                    int((ended - started).total_seconds() // 60)
                    if started and ended else None
                ),
            })

        return Response({
            "stations": items,
            "duration_options": list(self.DURATION_OPTIONS),
            "maintenance_timezone": settings.PRODUCTION_REPORTING_TIMEZONE,
            "maintenance_now_local": now.astimezone(tz).strftime("%Y-%m-%dT%H:%M"),
            "generated_at": now.isoformat(),
        })

    def post(self, request):
        try:
            role_code = request.user.profile.role.code
        except Exception:
            role_code = None
        if not (request.user.is_superuser or role_code == "MAINTENANCE"):
            return Response({"detail": "Only Maintenance users can change station maintenance status."}, status=403)
        from datetime import timedelta
        from core.models import Station, StationMaintenanceInterval, StationStatusNotification
        from core.services.time_buckets import reporting_timezone

        station_id = request.data.get("station_id")
        enabled = request.data.get("under_maintenance")
        if isinstance(enabled, str):
            enabled = enabled.lower() in {"true", "1", "yes"}
        if not isinstance(enabled, bool):
            return Response({"detail": "under_maintenance must be a boolean."}, status=400)

        try:
            station = Station.objects.select_related("production_line__plant").get(
                pk=station_id,
                is_active=True,
                production_line__is_active=True,
                production_line__plant__is_active=True,
            )
        except (Station.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Active station not found."}, status=404)

        now = timezone.now()
        with transaction.atomic():
            station = Station.objects.select_for_update().select_related(
                "production_line__plant"
            ).get(pk=station.pk)

            if enabled:
                raw_started = request.data.get("maintenance_started_at")
                if raw_started in (None, ""):
                    started_at = now
                else:
                    started_at = parse_datetime(str(raw_started).strip())
                    if started_at is None:
                        return Response(
                            {"detail": "maintenance_started_at must be a valid date and time."},
                            status=400,
                        )
                    if timezone.is_naive(started_at):
                        started_at = timezone.make_aware(started_at, reporting_timezone())
                if started_at > now:
                    return Response(
                        {"detail": "Maintenance start time cannot be in the future."},
                        status=400,
                    )

                active_interval = StationMaintenanceInterval.objects.filter(
                    station=station, started_at__lte=now,
                ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=now)).first()
                if active_interval:
                    return Response(
                        {"detail": "This station is already marked under maintenance."},
                        status=409,
                    )

                # Historical input must not overlap a previously recorded episode.
                overlaps_entered = StationMaintenanceInterval.objects.filter(
                    station=station, started_at__lt=now,
                ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=started_at))
                if overlaps_entered.exists():
                    return Response(
                        {"detail": "The entered maintenance start overlaps an existing maintenance period."},
                        status=409,
                    )

                # Older clients may still request one of the original bounded durations.
                raw_duration = request.data.get("duration_minutes")
                ended_at = None
                if raw_duration not in (None, ""):
                    try:
                        duration = int(raw_duration)
                    except (TypeError, ValueError):
                        return Response(
                            {"detail": "duration_minutes must be 15, 30, 45 or 60."},
                            status=400,
                        )
                    if duration not in self.DURATION_OPTIONS or str(raw_duration).strip() not in {
                        str(duration), f"{duration}.0"
                    }:
                        return Response(
                            {"detail": "duration_minutes must be 15, 30, 45 or 60."},
                            status=400,
                        )
                    ended_at = started_at + timedelta(minutes=duration)
                    if ended_at <= now:
                        return Response(
                            {"detail": "The selected duration has already elapsed; omit duration_minutes for an open maintenance period."},
                            status=400,
                        )

                StationMaintenanceInterval.objects.create(
                    station=station, started_at=started_at, ended_at=ended_at,
                )
                station.maintenance_started_at = started_at
                station.maintenance_until = ended_at
                station.save(update_fields=["maintenance_started_at", "maintenance_until", "updated_at"])
                StationStatusNotification.objects.filter(station=station).delete()
            else:
                active_interval = StationMaintenanceInterval.objects.filter(
                    station=station, started_at__lte=now,
                ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=now)).order_by("-started_at").first()
                if active_interval:
                    active_interval.ended_at = now
                    active_interval.save(update_fields=["ended_at", "updated_at"])
                    station.maintenance_started_at = active_interval.started_at
                    station.maintenance_until = now
                    station.save(update_fields=["maintenance_started_at", "maintenance_until", "updated_at"])
                elif station.maintenance_started_at and station.maintenance_until and station.maintenance_until > now:
                    StationMaintenanceInterval.objects.create(
                        station=station,
                        started_at=station.maintenance_started_at,
                        ended_at=now,
                    )
                    station.maintenance_until = now
                    station.save(update_fields=["maintenance_until", "updated_at"])
                StationStatusNotification.objects.filter(station=station).delete()

        return Response({
            "id": station.pk,
            "maintenance_active": bool(enabled),
            "maintenance_started_at": station.maintenance_started_at.isoformat() if station.maintenance_started_at else None,
            "maintenance_until": station.maintenance_until.isoformat() if station.maintenance_until else None,
        })
