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