import logging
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
from core.models import Plant, ProductionLine, Station, PLCDevice, PLCTag
from core.services.plc_excel import PLCWorkbookError, parse_plc_workbook

logger = logging.getLogger(__name__)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfCookieView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"detail": "CSRF cookie set."})


class CurrentUserView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            return Response({"authenticated": False, "is_superuser": False})
        return Response({
            "authenticated": True, "is_superuser": request.user.is_superuser,
            "username": request.user.get_username(),
        })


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
        return Response({
            "authenticated": True, "is_superuser": user.is_superuser,
            "username": user.get_username(),
        })


class SessionLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SuperuserAPIView(APIView):
    permission_classes = [IsSuperuser]


class PlantListView(SuperuserAPIView):
    def get(self, request):
        return Response([
            {"id": item.pk, "plant_id": item.plant_id, "name": item.name}
            for item in Plant.objects.filter(is_active=True).order_by("name")
        ])

    def post(self, request):
        plant_id = str(request.data.get("plant_id", "")).strip()
        name = str(request.data.get("name", "")).strip()
        if not plant_id or not name:
            return Response({"detail": "plant_id and name are required."}, status=400)
        if Plant.objects.filter(plant_id__iexact=plant_id).exists():
            return Response({"detail": "A Plant ID with this value already exists."}, status=400)
        item = Plant.objects.create(plant_id=plant_id, name=name)
        return Response({"id": item.pk, "plant_id": item.plant_id, "name": item.name}, status=201)


class LineListView(SuperuserAPIView):
    def get(self, request):
        plant_id = request.query_params.get("plant_id")
        if not plant_id:
            return Response({"detail": "plant_id is required."}, status=400)
        return Response([
            {"id": item.pk, "line_id": item.line_id, "name": item.name}
            for item in ProductionLine.objects.filter(
                plant_id=plant_id, plant__is_active=True, is_active=True
            ).order_by("name")
        ])

    def post(self, request):
        plant_id = request.data.get("plant_id")
        line_id = str(request.data.get("line_id", "")).strip()
        name = str(request.data.get("name", "")).strip()
        if not plant_id or not line_id or not name:
            return Response({"detail": "plant_id, line_id and name are required."}, status=400)
        try:
            plant = Plant.objects.get(pk=plant_id, is_active=True)
        except (Plant.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Selected Plant does not exist or is inactive."}, status=404)
        if ProductionLine.objects.filter(plant=plant, line_id__iexact=line_id).exists():
            return Response({"detail": "This Line ID already exists in the selected Plant."}, status=400)
        item = ProductionLine.objects.create(plant=plant, line_id=line_id, name=name)
        return Response({"id": item.pk, "line_id": item.line_id, "name": item.name}, status=201)


class StationListView(SuperuserAPIView):
    def get(self, request):
        line_id = request.query_params.get("line_id")
        if not line_id:
            return Response({"detail": "line_id is required."}, status=400)
        return Response([
            {"id": item.pk, "station_id": item.station_id, "name": item.name,
             "polling_interval_ms": item.polling_interval_ms,
             "reconnect_interval_ms": item.reconnect_interval_ms}
            for item in Station.objects.filter(
                production_line_id=line_id, production_line__is_active=True, is_active=True
            ).order_by("name")
        ])

    def post(self, request):
        line_id = request.data.get("line_id")
        station_id = str(request.data.get("station_id", "")).strip()
        name = str(request.data.get("name", "")).strip()
        if not line_id or not station_id or not name:
            return Response({"detail": "line_id, station_id and name are required."}, status=400)
        try:
            line = ProductionLine.objects.get(pk=line_id, plant__is_active=True, is_active=True)
        except (ProductionLine.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Selected Line does not exist or is inactive."}, status=404)
        if Station.objects.filter(production_line=line, station_id__iexact=station_id).exists():
            return Response({"detail": "This Station ID already exists in the selected Line."}, status=400)
        item = Station.objects.create(
            production_line=line, station_id=station_id, name=name,
            event_detection_config={
                "trigger_tag": "Result_MW3112", "active_values": [1, 2],
                "rearm_value": 0, "processing_value": 3,
                "result_mapping": {"1": "PASS", "2": "FAIL"},
                "require_processing": True,
            },
        )
        return Response({
            "id": item.pk, "station_id": item.station_id, "name": item.name,
            "polling_interval_ms": item.polling_interval_ms,
            "reconnect_interval_ms": item.reconnect_interval_ms,
        }, status=201)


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
                      "data_type": tag.data_type, "role": tag.role}
                     for tag in plc.tags.all()],
        } for plc in plcs])


class StationConfigurationDetailView(SuperuserAPIView):
    def get(self, request, station_id):
        try:
            station = Station.objects.get(pk=station_id, is_active=True)
        except Station.DoesNotExist:
            return Response({"detail": "Station not found."}, status=404)
        return Response({
            "id": station.pk, "station_id": station.station_id, "name": station.name,
            "plant": station.production_line.plant.name,
            "line": station.production_line.name,
            "plc_count": station.plcs.filter(is_active=True).count(),
            "tag_count": PLCTag.objects.filter(
                plc__station=station, plc__is_active=True, is_active=True
            ).count(),
        })


class PLCImportTemplateView(SuperuserAPIView):
    def get(self, request):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "PLC_Tags"
        sheet.append([
            "PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
            "Tag_Name", "Address", "Data_Type", "Role",
        ])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = "A1:J1"

        sample = workbook.create_sheet("Sample_Data")
        sample.append([
            "PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
            "Tag_Name", "Address", "Data_Type", "Role",
        ])
        sample_tags = [
            ("Coil_Short_MW3008", "MW3008", "measurement"),
            ("Continuity_ON_MW412", "MW412", "measurement"),
            ("Aging_Test_MW410", "MW410", "measurement"),
            ("Coil_to_Cont_COM_MW4004", "MW4004", "measurement"),
            ("Coil_to_Cont_NO_MW4002", "MW4002", "measurement"),
            ("Diode_Test_MW5026", "MW5026", "measurement"),
            ("Start_Time_MW438", "MW438", "measurement"),
            ("Pull_In_MW422", "MW422", "measurement"),
            ("Drop_Out_V_MW424", "MW424", "measurement"),
            ("Coil_Resistance_MW426", "MW426", "measurement"),
            ("Result_MW3112", "MW3112", "result"),
        ]
        for plc_id, plc_name, example_ip in (
            ("PLC_01", "Example PLC 1", "192.0.2.10"),
            ("PLC_02", "Example PLC 2", "192.0.2.11"),
        ):
            for tag_name, address, role in sample_tags:
                sample.append([
                    plc_id, plc_name, example_ip, "siemens_s7", 0, 1,
                    tag_name, address, "int16", role,
                ])
        sample.freeze_panes = "A2"
        sample.auto_filter.ref = f"A1:J{sample.max_row}"
        for column, width in {
            "A": 18, "B": 26, "C": 18, "D": 18, "E": 10,
            "F": 10, "G": 32, "H": 16, "I": 14, "J": 16,
        }.items():
            sample.column_dimensions[column].width = width
        help_sheet = workbook.create_sheet("Instructions")
        help_sheet.append(["PLC Configuration Workbook"])
        help_sheet.append(["PLC_Tags is the import sheet. Replace its contents with real PLC configuration before importing."])
        help_sheet.append(["Sample_Data is illustrative only. 192.0.2.10 and 192.0.2.11 are documentation IPs, not real PLC addresses."])
        help_sheet.append(["Only siemens_s7 is supported. Rack 0 and Slot 1 are the S7-1200 example defaults."])
        help_sheet.append(["Import the workbook against one selected Station in the administration page."])
        help_sheet.column_dimensions["A"].width = 120
        for column, width in {
            "A": 18, "B": 26, "C": 18, "D": 18, "E": 10,
            "F": 10, "G": 32, "H": 16, "I": 14, "J": 16,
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
        if error:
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
        if error:
            return error
        incoming_ids = {plc["plc_id"] for plc in plcs}
        stats = {"plcs_created": 0, "plcs_updated": 0, "plcs_deactivated": 0,
                 "tags_created": 0, "tags_deactivated": 0}
        with transaction.atomic():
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
                           data_type=tag["data_type"], role=tag["role"], is_active=True)
                    for tag in config["tags"]
                ])
                stats["tags_created"] += len(config["tags"])

        reload_status, reload_error = "not_running", None
        try:
            reload_status = collector_runtime.reload_if_running()
        except Exception as exc:
            logger.exception("Configuration committed, but collector reload failed.")
            reload_status, reload_error = "failed", str(exc)
        return Response({
            "saved": True, "semantics": "replace", "stats": stats,
            "collector_reload": reload_status, "collector_reload_error": reload_error,
        })
