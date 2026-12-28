"""Monthly production totals and schedule-derived production targets."""
import calendar
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.models import ProductionEvent, Station
from core.services.analytics import AnalyticsRequestError, resolve_scope
from core.services.production_schedule import (
    active_seconds,
    maintenance_windows,
    resolve_config,
    schedule_prefetch,
)
from core.services.time_buckets import local_day_bounds, reporting_timezone


def _parse_month(params):
    raw_month = params.get("month")
    if not raw_month:
        return datetime.now(reporting_timezone()).date().replace(day=1)
    if len(raw_month) != 7 or raw_month[4] != "-":
        raise AnalyticsRequestError("month must use YYYY-MM format.")
    try:
        return date.fromisoformat(f"{raw_month}-01")
    except ValueError as exc:
        raise AnalyticsRequestError("month must use YYYY-MM format.") from exc


def _target_for_month(scope, month_start, month_end):
    """Sum each station's hourly capacity multiplied by its net scheduled hours."""
    from datetime import UTC

    tz = reporting_timezone()
    start = datetime.combine(month_start, time.min, tzinfo=tz).astimezone(UTC)
    month_after_end = datetime.combine(month_end + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    now = timezone.now()
    effective_end = min(now, month_after_end)
    if effective_end < start:
        effective_end = start

    stations = list(
        Station.objects.filter(
            scope.station_filter(),
            is_active=True,
            production_line__is_active=True,
            production_line__plant__is_active=True,
        )
        .select_related("production_line", "production_line__plant")
        .prefetch_related(*schedule_prefetch())
        .order_by("pk")
    )

    station_targets = []
    missing = []
    total_target = Decimal("0")
    for station in stations:
        config = resolve_config(station)
        cycle = config.cycle_time_seconds
        if cycle is None or cycle <= 0 or not config.shifts:
            missing.append({
                "station_id": station.pk,
                "station": station.name,
                "reason": "Ideal cycle time is not configured." if cycle is None or cycle <= 0
                else "No enabled shift is configured.",
            })
            continue

        scheduled_seconds = active_seconds(config.shifts, tz, start, effective_end)
        net_seconds = active_seconds(
            config.shifts,
            tz,
            start,
            effective_end,
            exclusions=maintenance_windows(station, open_end=effective_end),
        )
        rate_per_hour = Decimal("3600") / Decimal(str(cycle))
        net_hours = Decimal(str(max(0.0, net_seconds))) / Decimal("3600")
        target = rate_per_hour * net_hours
        total_target += target
        station_targets.append({
            "station_id": station.pk,
            "station": station.name,
            "line": station.production_line.name,
            "target_per_hour": round(rate_per_hour, 3),
            "scheduled_hours": round(Decimal(str(scheduled_seconds)) / Decimal("3600"), 3),
            "maintenance_excluded_hours": round(
                Decimal(str(max(0.0, scheduled_seconds - net_seconds))) / Decimal("3600"), 3,
            ),
            "net_shift_hours": round(net_hours, 3),
            "target": round(target, 2),
        })

    station_count = len(stations)
    configured_count = len(station_targets)
    available = station_count > 0 and not missing
    return {
        "status": "available" if available else "not_configured",
        "target": round(total_target, 2) if available else None,
        "station_count": station_count,
        "configured_station_count": configured_count,
        "missing_station_count": len(missing),
        "stations": station_targets,
        "missing_stations": missing,
        "through_date": effective_end.astimezone(tz).date().isoformat() if effective_end > start else None,
    }


def monthly_production(params, scope=None):
    month_start = _parse_month(params)
    last_day = calendar.monthrange(month_start.year, month_start.month)[1]
    month_end = month_start.replace(day=last_day)
    start, end = local_day_bounds(month_start, month_end)
    scope = scope or resolve_scope(params)
    tz = reporting_timezone()

    rows = (
        ProductionEvent.objects.filter(
            scope.event_filter(), occurred_at__gte=start, occurred_at__lt=end,
        )
        .annotate(report_date=TruncDate("occurred_at", tzinfo=tz))
        .values("report_date")
        .annotate(
            total=Count("id"),
            passed=Count("id", filter=Q(result=ProductionEvent.Result.PASS)),
            failed=Count("id", filter=Q(result=ProductionEvent.Result.FAIL)),
        )
        .order_by("report_date")
    )
    by_date = {row["report_date"]: row for row in rows}
    days = []
    for day in range(1, last_day + 1):
        current = month_start.replace(day=day)
        row = by_date.get(current, {})
        days.append({
            "date": current.isoformat(),
            "day": day,
            "total": row.get("total", 0),
            "pass": row.get("passed", 0),
            "fail": row.get("failed", 0),
        })

    target = _target_for_month(scope, month_start, month_end)
    return {
        "scope": scope.describe(),
        "month": month_start.strftime("%Y-%m"),
        "timezone": str(tz),
        "totals": {
            "total": sum(item["total"] for item in days),
            "pass": sum(item["pass"] for item in days),
            "fail": sum(item["fail"] for item in days),
        },
        "target": target,
        "days": days,
    }
