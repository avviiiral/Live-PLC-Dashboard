"""Role-scoped line and station production-schedule endpoints.

Only Plant Heads, Production Heads and HOD/Managers can update schedules;
Line Heads and Maintenance can read schedules inside their assigned scope.
PLC configuration endpoints remain Super User only.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api.access import can_access_line, can_edit_schedule
from core.api.views import parse_ideal_cycle_time
from core.models import ConfigurationMode, ProductionLine, ProductionShift, Station
from core.services.production_schedule import (
    ScheduleError, effective_payload, parse_shifts, replace_shifts,
    resolve_config, schedule_prefetch, shift_payload,
)
from core.services.time_buckets import reporting_timezone

MODES = {ConfigurationMode.INHERIT.value, ConfigurationMode.CUSTOM.value}
SHIFTS_WITH_BREAKS = ProductionShift.objects.prefetch_related("breaks")


def _decimal(value):
    return float(value) if value is not None else None


def _parse_idle_timeout_minutes(value):
    """Convert a positive user-entered minute value into whole seconds."""
    message = "idle_timeout_minutes must be a positive number up to 1440, or null."
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return None, message
    try:
        minutes = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None, message
    if not minutes.is_finite() or minutes <= 0 or minutes > Decimal("1440"):
        return None, message
    seconds = (minutes * Decimal("60")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if seconds < 1:
        return None, message
    return int(seconds), None


def _unknown_fields(data, allowed):
    if not isinstance(data, dict):
        return Response({"detail": "A JSON object is required."}, status=400)
    unknown = set(data) - allowed
    if unknown:
        return Response({"detail": f"Unsupported field(s): {', '.join(sorted(unknown))}."}, status=400)
    return None


def _schedule_error(exc):
    return Response({"detail": "Invalid production schedule.", "errors": exc.messages}, status=400)


class ScopedScheduleAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @staticmethod
    def _authorize_line(request, line, write=False):
        if not can_access_line(request.user, line):
            return Response({"detail": "You do not have access to this production line."}, status=403)
        if write and not can_edit_schedule(request.user):
            return Response({"detail": "Your role can view schedules but cannot change them."}, status=403)
        return None


class LineProductionScheduleView(ScopedScheduleAPIView):
    """Default ideal cycle time, shifts and breaks of one production line."""

    parser_classes = [JSONParser]

    @staticmethod
    def _line(line_id):
        return ProductionLine.objects.select_related("plant").filter(
            pk=line_id, is_active=True, plant__is_active=True,
        ).first()

    @staticmethod
    def _payload(line):
        default = line.default_ideal_cycle_time_seconds
        return {
            "line": {
                "id": line.pk, "line_id": line.line_id, "name": line.name,
                "plant": {"id": line.plant.pk, "name": line.plant.name},
            },
            "default_ideal_cycle_time_seconds": _decimal(default),
            "timezone": reporting_timezone().key,
            "shifts": [shift_payload(record) for record in SHIFTS_WITH_BREAKS.filter(production_line=line)],
            "inheriting_stations": [
                {
                    "id": station.pk, "station_id": station.station_id, "name": station.name,
                    "inherits_cycle_time": station.cycle_time_mode == ConfigurationMode.INHERIT,
                    "inherits_schedule": station.schedule_mode == ConfigurationMode.INHERIT,
                }
                for station in line.stations.filter(is_active=True).order_by("name")
                if ConfigurationMode.INHERIT in (station.cycle_time_mode, station.schedule_mode)
            ],
        }

    def get(self, request, line_id):
        line = self._line(line_id)
        if line is None:
            return Response({"detail": "Production line not found."}, status=404)
        denied = self._authorize_line(request, line)
        if denied:
            return denied
        return Response(self._payload(line))

    def put(self, request, line_id):
        line = self._line(line_id)
        if line is None:
            return Response({"detail": "Production line not found."}, status=404)
        denied = self._authorize_line(request, line, write=True)
        if denied:
            return denied

        data = request.data
        error = _unknown_fields(data, {"default_ideal_cycle_time_seconds", "shifts"})
        if error:
            return error
        if "default_ideal_cycle_time_seconds" not in data or "shifts" not in data:
            return Response({
                "detail": "default_ideal_cycle_time_seconds and shifts are required."
            }, status=400)
        default, ideal_error = parse_ideal_cycle_time(data["default_ideal_cycle_time_seconds"])
        if ideal_error:
            return Response({
                "detail": ideal_error.replace("ideal_cycle_time", "default_ideal_cycle_time")
            }, status=400)
        try:
            shifts = parse_shifts(data["shifts"])
        except ScheduleError as exc:
            return _schedule_error(exc)

        with transaction.atomic():
            line = ProductionLine.objects.select_for_update().filter(
                pk=line_id, is_active=True, plant__is_active=True,
            ).first()
            if line is None:
                return Response({"detail": "Production line not found."}, status=404)
            denied = self._authorize_line(request, line, write=True)
            if denied:
                return denied
            line.default_ideal_cycle_time_seconds = default
            line.save(update_fields=["default_ideal_cycle_time_seconds", "updated_at"])
            replace_shifts(line, shifts)
        return Response(self._payload(self._line(line_id)))


class StationProductionScheduleView(ScopedScheduleAPIView):
    """Inherit/custom choice for a station's cycle time and schedule."""

    parser_classes = [JSONParser]

    @staticmethod
    def _station(station_id):
        return (
            Station.objects.select_related("production_line__plant")
            .prefetch_related(*schedule_prefetch())
            .filter(
                pk=station_id, is_active=True,
                production_line__is_active=True, production_line__plant__is_active=True,
            )
            .first()
        )

    @staticmethod
    def _payload(station):
        line = station.production_line
        return {
            "station": {
                "id": station.pk, "station_id": station.station_id, "name": station.name,
                "is_active": station.is_active,
                "line": {"id": line.pk, "line_id": line.line_id, "name": line.name},
                "plant": {"id": line.plant.pk, "name": line.plant.name},
            },
            "cycle_time_mode": station.cycle_time_mode,
            "ideal_cycle_time_seconds": _decimal(station.ideal_cycle_time_seconds),
            "idle_timeout_minutes": (
                round(station.no_result_alert_threshold_seconds / 60, 2)
                if station.no_result_alert_threshold_seconds is not None else None
            ),
            "schedule_mode": station.schedule_mode,
            "shifts": [shift_payload(record) for record in station.shifts.all()],
            "line_defaults": {
                "default_ideal_cycle_time_seconds": _decimal(line.default_ideal_cycle_time_seconds),
                "shifts": [shift_payload(record) for record in line.shifts.all()],
            },
            "effective": effective_payload(resolve_config(station)),
        }

    def get(self, request, station_id):
        station = self._station(station_id)
        if station is None:
            return Response({"detail": "Station not found."}, status=404)
        denied = self._authorize_line(request, station.production_line)
        if denied:
            return denied
        return Response(self._payload(station))

    def put(self, request, station_id):
        station = self._station(station_id)
        if station is None:
            return Response({"detail": "Station not found."}, status=404)
        denied = self._authorize_line(request, station.production_line, write=True)
        if denied:
            return denied

        data = request.data
        error = _unknown_fields(data, {
            "cycle_time_mode", "ideal_cycle_time_seconds", "idle_timeout_minutes", "schedule_mode", "shifts"
        })
        if error:
            return error
        cycle_mode, schedule_mode = data.get("cycle_time_mode"), data.get("schedule_mode")
        if cycle_mode not in MODES or schedule_mode not in MODES:
            return Response({
                "detail": "cycle_time_mode and schedule_mode must be INHERIT or CUSTOM."
            }, status=400)

        ideal = None
        if cycle_mode == ConfigurationMode.CUSTOM:
            ideal, ideal_error = parse_ideal_cycle_time(data.get("ideal_cycle_time_seconds"))
            if ideal_error or ideal is None:
                return Response({
                    "detail": ideal_error or "A custom cycle time needs ideal_cycle_time_seconds."
                }, status=400)
        elif data.get("ideal_cycle_time_seconds") is not None:
            return Response({
                "detail": "ideal_cycle_time_seconds is only accepted with cycle_time_mode CUSTOM."
            }, status=400)

        idle_timeout_seconds = None
        if "idle_timeout_minutes" in data:
            idle_timeout_seconds, timeout_error = _parse_idle_timeout_minutes(data["idle_timeout_minutes"])
            if timeout_error:
                return Response({"detail": timeout_error}, status=400)

        shifts = []
        if schedule_mode == ConfigurationMode.CUSTOM:
            if "shifts" not in data:
                return Response({"detail": "A custom schedule needs shifts."}, status=400)
            try:
                shifts = parse_shifts(data["shifts"])
            except ScheduleError as exc:
                return _schedule_error(exc)
        elif data.get("shifts"):
            return Response({
                "detail": "shifts are only accepted with schedule_mode CUSTOM."
            }, status=400)

        with transaction.atomic():
            station = Station.objects.select_for_update().select_related(
                "production_line"
            ).filter(
                pk=station_id, is_active=True,
                production_line__is_active=True, production_line__plant__is_active=True,
            ).first()
            if station is None:
                return Response({"detail": "Station not found."}, status=404)
            denied = self._authorize_line(request, station.production_line, write=True)
            if denied:
                return denied
            station.cycle_time_mode = cycle_mode
            station.ideal_cycle_time_seconds = ideal
            if "idle_timeout_minutes" in data:
                station.no_result_alert_threshold_seconds = idle_timeout_seconds
            station.schedule_mode = schedule_mode
            station.save(update_fields=[
                "cycle_time_mode", "ideal_cycle_time_seconds", "no_result_alert_threshold_seconds",
                "schedule_mode", "updated_at"
            ])
            replace_shifts(station, shifts)
        return Response(self._payload(self._station(station_id)))
