"""RBAC-scoped read-only history for automated email notifications."""
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api.access import allowed_line_queryset, profile_for
from core.models import PLCConnectionEmailLog, StationIdleEmailLog


class EmailNotificationHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        is_superuser = request.user.is_superuser
        if not is_superuser and profile_for(request.user) is None:
            return Response({"detail": "Your account has no assigned access scope."}, status=403)

        try:
            limit = int(request.query_params.get("limit", 100))
        except (TypeError, ValueError):
            return Response({"detail": "limit must be an integer."}, status=400)
        if not 1 <= limit <= 200:
            return Response({"detail": "limit must be between 1 and 200."}, status=400)

        idle_logs = StationIdleEmailLog.objects.select_related(
            "episode__station__production_line__plant"
        )
        plc_logs = PLCConnectionEmailLog.objects.select_related(
            "connection_episode__plc_device__station__production_line__plant"
        )
        if not is_superuser:
            lines = allowed_line_queryset(request.user)
            idle_logs = idle_logs.filter(episode__station__production_line__in=lines)
            plc_logs = plc_logs.filter(
                connection_episode__plc_device__station__production_line__in=lines
            )

        records = []
        for log in idle_logs.order_by("-created_at", "-pk")[:limit]:
            station = log.episode.station
            line = station.production_line
            records.append({
                "id": f"station-idle:{log.pk}",
                "type": "station_idle",
                "created_at": log.created_at.isoformat(),
                "sent_at": log.sent_at.isoformat() if log.sent_at else None,
                "delivery_status": log.delivery_status,
                "recipient": log.recipient if is_superuser else None,
                "escalation_level": log.escalation_level,
                "plant": line.plant.name,
                "line": line.name,
                "station": station.name,
                "station_id": station.station_id,
                "detail": f"Station idle escalation level {log.escalation_level}",
                "error_message": log.error_message if is_superuser else (
                    "Delivery failed" if log.error_message else ""
                ),
            })

        for log in plc_logs.order_by("-created_at", "-pk")[:limit]:
            plc = log.connection_episode.plc_device
            station = plc.station
            line = station.production_line
            records.append({
                "id": f"plc-connection:{log.pk}",
                "type": "plc_disconnection",
                "created_at": log.created_at.isoformat(),
                "sent_at": log.sent_at.isoformat() if log.sent_at else None,
                "delivery_status": log.delivery_status,
                "recipient": log.recipient if is_superuser else None,
                "escalation_level": None,
                "plant": line.plant.name,
                "line": line.name,
                "station": station.name,
                "station_id": station.station_id,
                "plc": plc.name,
                "plc_id": plc.plc_id,
                "detail": "PLC communication disconnection alert",
                "error_message": log.error_message if is_superuser else (
                    "Delivery failed" if log.error_message else ""
                ),
            })

        records.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
        return Response({
            "count": len(records[:limit]),
            "results": records[:limit],
            "recipient_addresses_visible": is_superuser,
        })
