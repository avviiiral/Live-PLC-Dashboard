"""Read-only production analytics endpoints for the dashboard.

Every endpoint requires an authenticated session (or HTTP Basic credentials,
following the project's REST framework defaults). PLC IP addresses and tag
memory addresses are returned only to superusers.
"""
from django.utils import timezone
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
    """List stations and activate/deactivate a bounded maintenance window."""

    DURATION_OPTIONS = (15, 30, 45, 60)

    def get(self, request):
        from core.models import Station
        now = timezone.now()
        stations = Station.objects.filter(
            is_active=True,
            production_line__is_active=True,
            production_line__plant__is_active=True,
        ).select_related("production_line__plant").order_by(
            "production_line__plant__name", "production_line__name", "name"
        )
        return Response({
            "stations": [{
                "id": station.pk,
                "code": station.station_id,
                "name": station.name,
                "line": station.production_line.name,
                "plant": station.production_line.plant.name,
                "maintenance_active": bool(station.maintenance_until and station.maintenance_until > now),
                "maintenance_started_at": station.maintenance_started_at.isoformat() if station.maintenance_started_at else None,
                "maintenance_until": station.maintenance_until.isoformat() if station.maintenance_until else None,
                "maintenance_duration_minutes": (
                    int((station.maintenance_until - station.maintenance_started_at).total_seconds() // 60)
                    if station.maintenance_started_at and station.maintenance_until
                    and station.maintenance_until > now else None
                ),
            } for station in stations],
            "duration_options": list(self.DURATION_OPTIONS),
            "generated_at": now.isoformat(),
        })

    def post(self, request):
        from datetime import timedelta
        from core.models import Station, StationStatusNotification

        station_id = request.data.get("station_id")
        enabled = request.data.get("under_maintenance")
        if isinstance(enabled, str):
            enabled = enabled.lower() in {"true", "1", "yes"}
        if not isinstance(enabled, bool):
            return Response({"detail": "under_maintenance must be a boolean."}, status=400)
        try:
            station = Station.objects.select_related("production_line__plant").get(
                pk=station_id, is_active=True,
                production_line__is_active=True, production_line__plant__is_active=True,
            )
        except (Station.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "Active station not found."}, status=404)

        now = timezone.now()
        if enabled:
            raw_duration = request.data.get("duration_minutes")
            try:
                duration = int(raw_duration)
            except (TypeError, ValueError):
                return Response({"detail": "duration_minutes must be 15, 30, 45 or 60."}, status=400)
            if duration not in self.DURATION_OPTIONS or str(raw_duration).strip() not in {
                str(duration), f"{duration}.0"
            }:
                return Response({"detail": "duration_minutes must be 15, 30, 45 or 60."}, status=400)
            station.maintenance_started_at = now
            station.maintenance_until = now + timedelta(minutes=duration)
            station.save(update_fields=["maintenance_started_at", "maintenance_until", "updated_at"])
            StationStatusNotification.objects.filter(station=station).delete()
        else:
            # Close the active window at the actual toggle-off time. Retain
            # both timestamps so the station idle clock excludes the elapsed
            # maintenance interval after monitoring resumes.
            if station.maintenance_started_at and station.maintenance_until and station.maintenance_until > now:
                station.maintenance_until = now
                station.save(update_fields=["maintenance_until", "updated_at"])
            StationStatusNotification.objects.filter(station=station).delete()

        return Response({
            "id": station.pk,
            "maintenance_active": bool(station.maintenance_until and station.maintenance_until > now),
            "maintenance_started_at": station.maintenance_started_at.isoformat() if station.maintenance_started_at else None,
            "maintenance_until": station.maintenance_until.isoformat() if station.maintenance_until else None,
        })
