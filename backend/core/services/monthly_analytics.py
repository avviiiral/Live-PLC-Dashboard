"""Daily production totals for a selected calendar month."""
import calendar
from datetime import date, datetime

from django.db.models import Count, Q
from django.db.models.functions import TruncDate

from core.models import ProductionEvent
from core.services.analytics import AnalyticsRequestError, resolve_scope
from core.services.time_buckets import local_day_bounds, reporting_timezone


def monthly_production(params, scope=None):
    raw_month = params.get("month")
    if raw_month:
        try:
            month_start = date.fromisoformat(f"{raw_month}-01")
        except ValueError as exc:
            raise AnalyticsRequestError("month must use YYYY-MM format.") from exc
        if len(raw_month) != 7 or raw_month[4] != "-":
            raise AnalyticsRequestError("month must use YYYY-MM format.")
    else:
        month_start = datetime.now(reporting_timezone()).date().replace(day=1)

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

    return {
        "scope": scope.describe(),
        "month": month_start.strftime("%Y-%m"),
        "timezone": str(tz),
        "totals": {
            "total": sum(item["total"] for item in days),
            "pass": sum(item["pass"] for item in days),
            "fail": sum(item["fail"] for item in days),
        },
        "days": days,
    }
