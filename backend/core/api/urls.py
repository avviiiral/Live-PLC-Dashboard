from django.urls import path

from core.api.dashboard import (
    DashboardHierarchyView, DashboardSummaryView, DashboardHourlyView, DashboardMonthlyProductionView,
    DashboardMachineUtilizationView, DashboardStationLiveView, DashboardRecentEventsView,
    DashboardProductionInactivityView, StationMaintenanceView,
)
from core.api.password_management import ChangePasswordView, ResetManagedUserPasswordView
from core.api.views import (
    CsrfCookieView, CurrentUserView, SessionLoginView, SessionLogoutView,
    PlantListView, LineListView, StationListView, StationPLCListView,
    StationConfigurationDetailView, PLCImportTemplateView,
    PLCImportPreviewView, PLCImportConfirmView, WebPushSubscriptionView, WebPushPublicKeyView,
)
from core.api.user_management import UserManagementView
from core.api.production_schedule import LineProductionScheduleView, StationProductionScheduleView
from core.api.email_notifications import EmailNotificationHistoryView

urlpatterns = [
    path("users/", UserManagementView.as_view(), name="user-management"),
    path("users/<int:user_id>/", UserManagementView.as_view(), name="user-management-detail"),
    path("users/<int:user_id>/password/", ResetManagedUserPasswordView.as_view(), name="user-password-reset"),
    path("auth/csrf/", CsrfCookieView.as_view(), name="api-csrf"),
    path("auth/me/", CurrentUserView.as_view(), name="api-current-user"),
    path("auth/login/", SessionLoginView.as_view(), name="api-login"),
    path("auth/logout/", SessionLogoutView.as_view(), name="api-logout"),
    path("auth/password/change/", ChangePasswordView.as_view(), name="api-password-change"),
    path("notifications/email/history/", EmailNotificationHistoryView.as_view(), name="email-notification-history"),
    path("notifications/push/public-key/", WebPushPublicKeyView.as_view(), name="web-push-public-key"),
    path("notifications/push/subscription/", WebPushSubscriptionView.as_view(), name="web-push-subscription"),
    path("config/plants/", PlantListView.as_view(), name="config-plants"),
    path("config/lines/", LineListView.as_view(), name="config-lines"),
    path("config/stations/", StationListView.as_view(), name="config-stations"),
    path(
        "config/lines/<int:line_id>/production-schedule/",
        LineProductionScheduleView.as_view(), name="config-line-production-schedule",
    ),
    path(
        "config/stations/<int:station_id>/production-schedule/",
        StationProductionScheduleView.as_view(), name="config-station-production-schedule",
    ),
    path("config/stations/<int:station_id>/", StationConfigurationDetailView.as_view(), name="config-station-detail"),
    path("config/stations/<int:station_id>/plcs/", StationPLCListView.as_view(), name="config-station-plcs"),
    path("config/plc-import/template/", PLCImportTemplateView.as_view(), name="plc-import-template"),
    path("config/plc-import/preview/", PLCImportPreviewView.as_view(), name="plc-import-preview"),
    path("config/plc-import/confirm/", PLCImportConfirmView.as_view(), name="plc-import-confirm"),
    path("dashboard/hierarchy/", DashboardHierarchyView.as_view(), name="dashboard-hierarchy"),
    path("dashboard/summary/", DashboardSummaryView.as_view(), name="dashboard-summary"),
    path("dashboard/hourly/", DashboardHourlyView.as_view(), name="dashboard-hourly"),
    path("dashboard/monthly-production/", DashboardMonthlyProductionView.as_view(), name="dashboard-monthly-production"),
    path("dashboard/machine-utilization/", DashboardMachineUtilizationView.as_view(), name="dashboard-machine-utilization"),
    path("dashboard/station-live/", DashboardStationLiveView.as_view(), name="dashboard-station-live"),
    path("dashboard/recent-events/", DashboardRecentEventsView.as_view(), name="dashboard-recent-events"),
    path("dashboard/station-maintenance/", StationMaintenanceView.as_view(), name="dashboard-station-maintenance"),
    path("dashboard/production-inactivity/", DashboardProductionInactivityView.as_view(), name="dashboard-production-inactivity"),
]
