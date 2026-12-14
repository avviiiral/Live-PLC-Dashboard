import logging
from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from openpyxl import Workbook
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from collector.services.runtime import collector_runtime
from core.api.permissions import IsSuperuser
from core.api.access import (
    allowed_line_queryset, allowed_plant_queryset, can_edit_maintenance,
    can_edit_schedule, child_roles_for, profile_for,
)
from core.models import ConfigurationMode, Plant, ProductionLine, Station, PLCDevice, PLCTag, StationDataTable
from core.services.machine_state import MachineStateConfigError, parse_machine_state_config
from core.services.plc_excel import PLCWorkbookError, parse_plc_workbook
from core.services.station_tables import StationTableError, ensure_station_table

logger = logging.getLogger(__name__)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfCookieView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"detail": "CSRF cookie set."})


def current_user_payload(user):
    profile = profile_for(user)
    return {
        "authenticated": True,
        "id": user.pk,
        "is_superuser": user.is_superuser,
        "username": user.get_username(),
        "role": "SUPER_USER" if user.is_superuser else (profile.role.code if profile else None),
        "role_label": "Super User" if user.is_superuser else (profile.role.name if profile else None),
        "can_manage_users": bool(child_roles_for(user)),
        "can_edit_schedule": can_edit_schedule(user),
        "can_edit_maintenance": can_edit_maintenance(user),
    }


class CurrentUserView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            return Response({
                "authenticated": False,
                "is_superuser": False,
                "role": None,
                "role_label": None,
                "can_manage_users": False,
                "can_edit_schedule": False,
                "can_edit_maintenance": False,
            })
        return Response(current_user_payload(request.user))


@method_decorator(csrf_protect, name="dispatch")
class SessionLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]

    def post(self, request):
        username = str(request.data.get("username", "")).strip()
        password = str(request.data.get("password", ""))
        user = authenticate(request, username=username, password=password)
        if user is None:
            return Response({"detail": "Invalid username or password."}, status=status.HTTP_400_BAD_REQUEST)
        if not user.is_active:
            return Response({"detail": "This account is inactive."}, status=status.HTTP_403_FORBIDDEN)
        login(request, user)
        return Response(current_user_payload(user))


class SessionLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SuperuserAPIView(APIView):
    permission_classes = [IsSuperuser]


IDEAL_CYCLE_TIME_MIN = Decimal("0.001")
IDEAL_CYCLE_TIME_MAX = Decimal("999999.999")


def parse_ideal_cycle_time(value):
    """Return (Decimal | None, error). Accepts a positive number of seconds or null."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if isinstance(value, bool):
        return None, "ideal_cycle_time_seconds must be a positive number of seconds or null."
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None, "ideal_cycle_time_seconds must be a positive number of seconds or null."
    if not number.is_finite():
        return None, "ideal_cycle_time_seconds must be a finite number."
    # Range check before quantize(): quantizing a huge value raises InvalidOperation.
    if number < IDEAL_CYCLE_TIME_MIN or number > IDEAL_CYCLE_TIME_MAX:
        return None, "ideal_cycle_time_seconds must be between 0.001 and 999999.999 seconds."
    return number.quantize(Decimal("0.001")), None


def station_payload(station):
    ideal = station.ideal_cycle_time_seconds
    effective = station.effective_ideal_cycle_time_seconds
    return {
        "id": station.pk, "station_id": station.station_id, "name": station.name,
        "polling_interval_ms": station.polling_interval_ms,
        "reconnect_interval_ms": station.reconnect_interval_ms,
        "ideal_cycle_time_seconds": float(ideal) if ideal is not None else None,
        "cycle_time_mode": station.cycle_time_mode,
        "effective_ideal_cycle_time_seconds": float(effective) if effective is not None else None,
        "schedule_mode": station.schedule_mode,
        "machine_state_config": station.machine_state_config or None,
        "no_result_alert_threshold_seconds":station.no_result_alert_threshold_seconds,
    }


class ScopedHierarchyAPIView(APIView):
    """Hierarchy reads are scoped; hierarchy mutations remain Super User only."""
    permission_classes = [IsAuthenticated]

    @staticmethod
    def require_superuser(request):
        if not request.user.is_superuser:
            return Response({"detail": "Only a Super User can modify plant, line or station configuration."}, status=403)
        return None

    @staticmethod
    def has_access_profile(user):
        return user.is_superuser or profile_for(user) is not None


class PlantListView(ScopedHierarchyAPIView):
    def get(self, request):
        if not self.has_access_profile(request.user):
            return Response({"detail": "Your account has no assigned access scope."}, status=403)
        return Response([
            {"id": item.pk, "plant_id": item.plant_id, "name": item.name}
            for item in allowed_plant_queryset(request.user).order_by("name")
        ])

    def post(self, request):
        denied = self.require_superuser(request)
        if denied:
            return denied
        name = str(request.data.get("name", "")).strip()
        if not name:
            return Response({"detail": "name is required."}, status=400)
        if Plant.objects.filter(name__iexact=name).exists():
            return Response({"detail": "A Plant with this name already exists."}, status=400)
        try:
            item = Plant.objects.create(name=name)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"id": item.pk, "plant_id": item.plant_id, "name": item.name}, status=201)


class LineListView(ScopedHierarchyAPIView):
    def get(self, request):
        plant_id = request.query_params.get("plant_id")
        if not plant_id:
            return Response({"detail": "plant_id is required."}, status=400)
        if not self.has_access_profile(request.user):
            return Response({"detail": "Your account has no assigned access scope."}, status=403)
        if not allowed_plant_queryset(request.user).filter(pk=plant_id).exists():
            return Response({"detail": "You do not have access to this plant."}, status=403)
        return Response([
            {"id": item.pk, "line_id": item.line_id, "name": item.name}
            for item in allowed_line_queryset(request.user).filter(
                plant_id=plant_id, plant__is_active=True, is_active=True
            ).order_by("name")
        ])

    def post(self, request):
        denied = self.require_superuser(request)
        if denied:
            return denied
        plant_id = request.data.get("plant_id")
        name = str(request.data.get("name", "")).strip()
        if not plant_id or not name:
            return Response({"detail": "plant_id and name are required."}, status=400)
        try:
            plant = Plant.objects.get(pk=plant_id, is_active=True)
        except (Plant.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Selected Plant does not exist or is inactive."}, status=404)
        if ProductionLine.objects.filter(plant=plant, name__iexact=name).exists():
            return Response({"detail": "A Line with this name already exists in the selected Plant."}, status=400)
        try:
            item = ProductionLine.objects.create(plant=plant, name=name)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"id": item.pk, "line_id": item.line_id, "name": item.name}, status=201)


class StationListView(ScopedHierarchyAPIView):
    def get(self, request):
        line_id = request.query_params.get("line_id")
        if not line_id:
            return Response({"detail": "line_id is required."}, status=400)
        if not self.has_access_profile(request.user):
            return Response({"detail": "Your account has no assigned access scope."}, status=403)
        if not allowed_line_queryset(request.user).filter(pk=line_id).exists():
            return Response({"detail": "You do not have access to this production line."}, status=403)
        return Response([
            station_payload(item)
            for item in Station.objects.filter(
                production_line_id=line_id, production_line__is_active=True, is_active=True
            ).select_related("production_line").order_by("name")
        ])

    def post(self, request):
        denied = self.require_superuser(request)
        if denied:
            return denied
        line_id = request.data.get("line_id")
        name = str(request.data.get("name", "")).strip()
        if not line_id or not name:
            return Response({"detail": "line_id and name are required."}, status=400)
        try:
            line = ProductionLine.objects.get(pk=line_id, plant__is_active=True, is_active=True)
        except (ProductionLine.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Selected Line does not exist or is inactive."}, status=404)
        if Station.objects.filter(production_line=line, name__iexact=name).exists():
            return Response({"detail": "A Station with this name already exists in the selected Line."}, status=400)
        ideal, ideal_error = parse_ideal_cycle_time(request.data.get("ideal_cycle_time_seconds"))
        if ideal_error:
            return Response({"detail": ideal_error}, status=400)
        try:
            with transaction.atomic():
                item = Station.objects.create(
                    production_line=line, name=name, ideal_cycle_time_seconds=ideal,
                    cycle_time_mode=ConfigurationMode.INHERIT if ideal is None else ConfigurationMode.CUSTOM,
                    event_detection_config={
                        "trigger_tag": "Result_MW3112", "active_values": [1, 2],
                        "rearm_value": 0, "processing_value": 3,
                        "result_mapping": {"1": "PASS", "2": "FAIL"},
                        "require_processing": True,
                    },
                )
                # The station's physical production table is created with the station.
                schema = ensure_station_table(item)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        except StationTableError as exc:
            logger.exception("Station production table could not be created.")
            return Response({"detail": f"Station production table could not be created: {exc}"}, status=500)
        return Response({**station_payload(item), "table_name": schema.table_name}, status=201)


class StationPLCListView(SuperuserAPIView):
    def get(self, request, station_id):
        plcs = PLCDevice.objects.filter(station_id=station_id, is_active=True).prefetch_related(
            Prefetch("tags", queryset=PLCTag.objects.filter(is_active=True))
        ).order_by("name")
        return Response([{
            "id": plc.pk, "plc_id": plc.plc_id, "name": plc.name,
            "ip_address": plc.ip_address, "protocol": plc.protocol,
            "rack": plc.rack, "slot": plc.slot,
            "tags": [{"id": tag.pk, "name": tag.name, "address": tag.address,
                      "data_type": tag.data_type, "role": tag.role,
                      "include_in_failure_analysis": tag.include_in_failure_analysis,
                      "state_mapping": tag.state_mapping}
                     for tag in plc.tags.all()],
        } for plc in plcs])


class StationConfigurationDetailView(SuperuserAPIView):
    parser_classes = [JSONParser]

    def _detail(self, station):
        data_table = StationDataTable.objects.filter(station=station).first()
        return {
            **station_payload(station),
            "plant": station.production_line.plant.name,
            "line": station.production_line.name,
            "plc_count": station.plcs.filter(is_active=True).count(),
            "tag_count": PLCTag.objects.filter(
                plc__station=station, plc__is_active=True, is_active=True
            ).count(),
            "machine_state_tag_count": PLCTag.objects.filter(
                plc__station=station, plc__is_active=True, is_active=True, role=PLCTag.TagRole.MACHINE_STATE,
            ).count(),
            "table_name": data_table.table_name if data_table else None,
            "table_columns": data_table.columns.filter(is_active=True).count() if data_table else 0,
        }

    def get(self, request, station_id):
        try:
            station = Station.objects.select_related("production_line__plant").get(pk=station_id, is_active=True)
        except Station.DoesNotExist:
            return Response({"detail": "Station not found."}, status=404)
        return Response(self._detail(station))

    def patch(self, request, station_id):
        editable = {
            "ideal_cycle_time_seconds",
            "machine_state_config",
            "no_result_alert_threshold_seconds",
        }
        unknown = set(request.data) - editable
        if unknown:
            return Response({"detail": f"Unsupported field(s): {', '.join(sorted(unknown))}."}, status=400)
        if not editable & set(request.data):
            return Response(
                {"detail": "At least one editable station configuration field is required."},
                status=400,
            )
        updates = {}
        if "ideal_cycle_time_seconds" in request.data:
            ideal, error = parse_ideal_cycle_time(request.data["ideal_cycle_time_seconds"])
            if error:
                return Response({"detail": error}, status=400)
            updates["ideal_cycle_time_seconds"] = ideal
            # A station value is an override; clearing it returns the station to the line default.
            updates["cycle_time_mode"] = ConfigurationMode.INHERIT if ideal is None else ConfigurationMode.CUSTOM
        if "machine_state_config" in request.data:
            try:
                updates["machine_state_config"] = parse_machine_state_config(request.data["machine_state_config"]) or {}
            except MachineStateConfigError as exc:
                return Response({"detail": str(exc)}, status=400)
        if "no_result_alert_threshold_seconds" in request.data:
            raw_threshold = request.data["no_result_alert_threshold_seconds"]
            if raw_threshold is None or raw_threshold == "":
                updates["no_result_alert_threshold_seconds"] = None
            else:
                try:
                    if isinstance(raw_threshold, bool):
                        raise ValueError
                    threshold = int(raw_threshold)
                    if threshold < 1 or str(raw_threshold).strip() not in {str(threshold), f"+{threshold}"}:
                        raise ValueError
                except (TypeError, ValueError):
                    return Response(
                        {"detail": "no_result_alert_threshold_seconds must be a positive integer or null."},
                        status=400,
                    )
                updates["no_result_alert_threshold_seconds"] = threshold
        with transaction.atomic():
            try:
                station = Station.objects.select_for_update().select_related(
                    "production_line__plant"
                ).get(pk=station_id, is_active=True)
            except Station.DoesNotExist:
                return Response({"detail": "Station not found."}, status=404)
            for field, value in updates.items():
                setattr(station, field, value)
            station.save(update_fields=[*updates, "updated_at"])
        detail = self._detail(station)
        if "machine_state_config" in updates:
            # Running collectors read the mapping at start-up.
            try:
                detail["collector_reload"] = collector_runtime.reload_if_running()
            except Exception:
                logger.exception("Machine state configuration saved, but collector reload failed.")
                detail["collector_reload"] = "failed"
        return Response(detail)


class PLCImportTemplateView(SuperuserAPIView):
    def get(self, request):
        workbook = Workbook()
        sheet = workbook.worksheets[0]  # the default (active) sheet of a new workbook
        sheet.title = "PLC_Tags"
        sheet.append([
            "PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
            "Tag_Name", "Address", "Data_Type", "Role", "Include_In_Failure_Analysis",
            "State_Mapping_JSON",
        ])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = "A1:L1"

        sample = workbook.create_sheet("Sample_Data")
        sample.append([
            "PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
            "Tag_Name", "Address", "Data_Type", "Role", "Include_In_Failure_Analysis",
            "State_Mapping_JSON",
        ])
        sample_tags = [
            ("Coil_Short_MW3008", "MW3008", "measurement", True),
            ("Continuity_ON_MW412", "MW412", "measurement", True),
            ("Aging_Test_MW410", "MW410", "measurement", True),
            ("Coil_to_Cont_COM_MW4004", "MW4004", "measurement", True),
            ("Coil_to_Cont_NO_MW4002", "MW4002", "measurement", True),
            ("Diode_Test_MW5026", "MW5026", "measurement", False),
            ("Start_Time_MW438", "MW438", "measurement", False),
            ("Pull_In_MW422", "MW422", "measurement", True),
            ("Drop_Out_V_MW424", "MW424", "measurement", True),
            ("Coil_Resistance_MW426", "MW426", "measurement", True),
            ("Result_MW3112", "MW3112", "result", False),
        ]
        for plc_id, plc_name, example_ip in (
            ("PLC_01", "Example PLC 1", "192.0.2.10"),
            ("PLC_02", "Example PLC 2", "192.0.2.11"),
        ):
            for tag_name, address, role, include_in_failure_analysis in sample_tags:
                sample.append([
                    plc_id, plc_name, example_ip, "siemens_s7", 0, 1,
                    tag_name, address, "int16", role, include_in_failure_analysis, "{}",
                ])
        sample.freeze_panes = "A2"
        sample.auto_filter.ref = f"A1:L{sample.max_row}"
        for column, width in {
            "A": 18, "B": 26, "C": 18, "D": 18, "E": 10,
            "F": 10, "G": 32, "H": 16, "I": 14, "J": 16, "K": 30, "L": 42,
        }.items():
            sample.column_dimensions[column].width = width
        help_sheet = workbook.create_sheet("Instructions")
        help_sheet.append(["PLC Configuration Workbook"])
        help_sheet.append(["PLC_Tags is the import sheet. Replace its contents with real PLC configuration before importing."])
        help_sheet.append(["Sample_Data is illustrative only. 192.0.2.10 and 192.0.2.11 are documentation IPs, not real PLC addresses."])
        help_sheet.append(["Only siemens_s7 is supported. Rack 0 and Slot 1 are the S7-1200 example defaults."])
        help_sheet.append(["Set Include_In_Failure_Analysis to TRUE for in-process tests and FALSE for diagnostic/non-failure tags. Blank values default to TRUE."])
        help_sheet.append(["State_Mapping_JSON is optional and configured per tag. Map that PLC tag's raw values to semantic labels such as PASS, FAIL or NOT_TESTED. Leave it empty to prevent the tag from classifying failure reasons."])
        help_sheet.append(["Result-role tags are always excluded from failure-reason classification, regardless of this setting."])
        help_sheet.append(["Optional: give at most one tag per PLC the Role machine_state (the PLC's machine running/stopped signal). Its running and stopped values are set per station in PLC Configuration."])
        help_sheet.append(["Import the workbook against one selected Station in the administration page."])
        help_sheet.column_dimensions["A"].width = 120
        for column, width in {
            "A": 18, "B": 26, "C": 18, "D": 18, "E": 10,
            "F": 10, "G": 32, "H": 16, "I": 14, "J": 16, "K": 30,
        }.items():
            sheet.column_dimensions[column].width = width
        output = BytesIO()
        workbook.save(output)
        response = HttpResponse(
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="PLC_Configuration_Template.xlsx"'
        return response


class PLCImportBaseView(SuperuserAPIView):
    parser_classes = [MultiPartParser, FormParser]

    def validate_upload(self, request):
        station_id = request.data.get("station_id")
        upload = request.FILES.get("file")
        if not station_id:
            return None, None, Response({"detail": "station_id is required."}, status=400)
        try:
            station = Station.objects.select_related("production_line__plant").get(
                pk=station_id, is_active=True
            )
        except (Station.DoesNotExist, ValueError, TypeError):
            return None, None, Response({"detail": "Selected station does not exist or is inactive."}, status=404)
        try:
            plcs = parse_plc_workbook(upload, station)
        except PLCWorkbookError as exc:
            return station, None, Response({"valid": False, "errors": exc.errors}, status=400)
        return station, plcs, None


class PLCImportPreviewView(PLCImportBaseView):
    def post(self, request):
        station, plcs, error = self.validate_upload(request)
        if station is None or plcs is None:
            return error
        return Response({
            "valid": True,
            "station": {"id": station.pk, "name": station.name,
                        "line": station.production_line.name,
                        "plant": station.production_line.plant.name},
            "plc_count": len(plcs),
            "tag_count": sum(len(plc["tags"]) for plc in plcs),
            "plcs": plcs, "semantics": "replace",
        })


class PLCImportConfirmView(PLCImportBaseView):
    def post(self, request):
        station, plcs, error = self.validate_upload(request)
        if station is None or plcs is None:
            return error
        incoming_ids = {plc["plc_id"] for plc in plcs}
        stats = {"plcs_created": 0, "plcs_updated": 0, "plcs_deactivated": 0,
                 "tags_created": 0, "tags_deactivated": 0}
        try:
            with transaction.atomic():
                schema = self._replace_configuration(station, plcs, incoming_ids, stats)
        except StationTableError as exc:
            logger.exception("Station production table could not be synchronized; import rolled back.")
            return Response({
                "saved": False,
                "detail": f"Station production table could not be synchronized: {exc}. "
                          "No configuration changes were applied.",
            }, status=500)

        reload_status, reload_error = "not_running", None
        try:
            reload_status = collector_runtime.reload_if_running()
        except Exception as exc:
            logger.exception("Configuration committed, but collector reload failed.")
            reload_status, reload_error = "failed", str(exc)
        return Response({
            "saved": True, "semantics": "replace", "stats": stats,
            "station_table": schema.table_name,
            "station_table_active_columns": sum(1 for column in schema.columns if column.is_active),
            "collector_reload": reload_status, "collector_reload_error": reload_error,
        })

    @staticmethod
    def _replace_configuration(station, plcs, incoming_ids, stats):
        """Apply replace semantics inside the caller's transaction."""
        station = Station.objects.select_for_update().get(pk=station.pk)
        existing = list(PLCDevice.objects.filter(station=station))
        for plc in existing:
            if plc.plc_id not in incoming_ids and plc.is_active:
                plc.is_active = False
                plc.connection_status = PLCDevice.ConnectionStatus.DISCONNECTED
                plc.last_error = "Deactivated by station PLC configuration replacement."
                plc.save(update_fields=["is_active", "connection_status", "last_error", "updated_at"])
                stats["plcs_deactivated"] += 1
                stats["tags_deactivated"] += plc.tags.filter(is_active=True).update(is_active=False)
        for config in plcs:
            plc, created = PLCDevice.objects.update_or_create(
                station=station, plc_id=config["plc_id"],
                defaults={
                    "name": config["name"], "ip_address": config["ip_address"],
                    "protocol": config["protocol"], "rack": config["rack"],
                    "slot": config["slot"], "is_active": True,
                    "connection_status": PLCDevice.ConnectionStatus.UNKNOWN,
                    "last_seen_at": None, "last_error": "",
                },
            )
            stats["plcs_created" if created else "plcs_updated"] += 1
            stats["tags_deactivated"] += plc.tags.filter(is_active=True).update(is_active=False)
            PLCTag.objects.bulk_create([
                PLCTag(plc=plc, name=tag["name"], address=tag["address"],
                       data_type=tag["data_type"], role=tag["role"],
                       include_in_failure_analysis=tag["include_in_failure_analysis"],
                       state_mapping=tag.get("state_mapping", {}), is_active=True)
                for tag in config["tags"]
            ])
            stats["tags_created"] += len(config["tags"])
        # Extend the station table with the new tag columns. Columns of
        # tags omitted from the workbook are kept (marked inactive).
        return ensure_station_table(station)


class WebPushSubscriptionView(APIView):
    """Register or remove the current user's browser push subscription."""
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    def post(self, request):
        subscription = request.data.get("subscription")
        if not isinstance(subscription, dict):
            subscription = request.data
        endpoint = subscription.get("endpoint")
        keys = subscription.get("keys")
        if not isinstance(keys, dict):
            keys = {}
        p256dh, auth = keys.get("p256dh"), keys.get("auth")
        if not all(isinstance(value, str) and value for value in (endpoint, p256dh, auth)):
            return Response({"detail": "A valid Push API subscription is required."}, status=400)
        from core.models import WebPushSubscription
        WebPushSubscription.objects.update_or_create(
            endpoint=endpoint,
            defaults={"user": request.user, "p256dh": p256dh, "auth": auth},
        )
        return Response({"enabled": True}, status=201)

    def delete(self, request):
        endpoint = request.data.get("endpoint")
        if not endpoint:
            return Response({"detail": "endpoint is required."}, status=400)
        from core.models import WebPushSubscription
        WebPushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
        return Response(status=204)


class WebPushPublicKeyView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.conf import settings
        if not settings.WEB_PUSH_VAPID_PUBLIC_KEY:
            return Response({"detail": "Web Push is not configured on the server."}, status=503)
        return Response({"public_key": settings.WEB_PUSH_VAPID_PUBLIC_KEY})

