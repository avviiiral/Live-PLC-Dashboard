from django.urls import path

from core.api.views import (
    CsrfCookieView, CurrentUserView, SessionLoginView, SessionLogoutView,
    PlantListView, LineListView, StationListView, StationPLCListView,
    StationConfigurationDetailView, PLCImportTemplateView,
    PLCImportPreviewView, PLCImportConfirmView,
)

urlpatterns = [
    path("auth/csrf/", CsrfCookieView.as_view(), name="api-csrf"),
    path("auth/me/", CurrentUserView.as_view(), name="api-current-user"),
    path("auth/login/", SessionLoginView.as_view(), name="api-login"),
    path("auth/logout/", SessionLogoutView.as_view(), name="api-logout"),
    path("config/plants/", PlantListView.as_view(), name="config-plants"),
    path("config/lines/", LineListView.as_view(), name="config-lines"),
    path("config/stations/", StationListView.as_view(), name="config-stations"),
    path("config/stations/<int:station_id>/", StationConfigurationDetailView.as_view(), name="config-station-detail"),
    path("config/stations/<int:station_id>/plcs/", StationPLCListView.as_view(), name="config-station-plcs"),
    path("config/plc-import/template/", PLCImportTemplateView.as_view(), name="plc-import-template"),
    path("config/plc-import/preview/", PLCImportPreviewView.as_view(), name="plc-import-preview"),
    path("config/plc-import/confirm/", PLCImportConfirmView.as_view(), name="plc-import-confirm"),
]
