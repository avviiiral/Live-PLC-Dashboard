"""SMTP email delivery and scope-aware recipient resolution."""
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db.models import Q
from django.db import transaction
from django.utils import timezone

from core.api.access import allowed_line_queryset
from core.models import UserProfile

logger = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def valid_email(value):
    value = (value or "").strip()
    return value if EMAIL_RE.fullmatch(value) else None


def _profiles(role_codes):
    return UserProfile.objects.filter(
        role__code__in=role_codes,
        user__is_active=True,
    ).select_related("user", "role").filter(
        Q(user__email__isnull=False) & ~Q(user__email="")
    )


def station_idle_recipients(station, level):
    """Return deduplicated valid addresses for the relevant role and station scope."""
    scope = station.production_line
    mapping = {
        1: ("LINE_HEAD", "MAINTENANCE"),
        2: ("HOD_MANAGER",),
        3: ("PRODUCTION_HEAD",),
        4: ("PLANT_HEAD",),
    }
    role_codes = mapping.get(level, ())
    results = set()
    for profile in _profiles(role_codes):
        # Reuse the same resource-scope policy enforced by dashboard/API access.
        matches = allowed_line_queryset(profile.user).filter(pk=scope.pk).exists()
        address = valid_email(profile.user.email) if matches else None
        if address:
            results.add(address.lower())
    return sorted(results)


def superuser_recipients():
    User = get_user_model()
    return sorted({
        email.lower()
        for user in User.objects.filter(is_active=True, is_superuser=True).exclude(email="")
        if (email := valid_email(user.email))
    })


def _send(subject, text_body, html_body, recipient):
    """Send to the intended recipient and CC every other active Super User."""
    primary_recipient = (recipient or "").strip().lower()
    cc_recipients = [
        address for address in superuser_recipients()
        if address != primary_recipient
    ]
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[recipient],
        cc=cc_recipients,
    )
    if html_body:
        message.attach_alternative(html_body, "text/html")
    return message.send(fail_silently=False)


def deliver_log(log, subject, text_body, html_body, now=None):
    """Retry one recipient delivery with bounded exponential backoff; persist every outcome."""
    now = now or timezone.now()
    log.attempt_count += 1
    try:
        delivered = _send(subject, text_body, html_body, log.recipient)
        if delivered != 1:
            raise RuntimeError("SMTP backend did not confirm exactly one message delivery.")
    except Exception as exc:
        log.delivery_status = log.Delivery.FAILED
        log.error_message = str(exc)[:4000]
        # Bounded backoff: 1, 2, 4, 8, 16, 32, then 60 minutes.
        delay_minutes = min(60, 2 ** min(log.attempt_count - 1, 6))
        log.next_retry_at = now + timedelta(minutes=delay_minutes)
        log.save(update_fields=[
            "attempt_count", "delivery_status", "error_message", "next_retry_at",
        ])
        logger.warning("Email delivery failed for log %s: %s", log.pk, exc)
        return False

    log.delivery_status = log.Delivery.SENT
    log.sent_at = now
    log.error_message = ""
    log.save(update_fields=["attempt_count", "delivery_status", "sent_at", "error_message"])
    return True



def deliver_locked_log(model, log_id, subject, text_body, html_body, now=None):
    """Serialize one recipient send across worker processes with a database row lock."""
    now = now or timezone.now()
    with transaction.atomic():
        log = model.objects.select_for_update().get(pk=log_id)
        if log.delivery_status == log.Delivery.SENT or log.next_retry_at > now:
            return False
        return deliver_log(log, subject, text_body, html_body, now=now)


def line_head_recipients(production_line):
    """Return valid, deduplicated email addresses of active Line Heads assigned to a line."""
    results = set()
    for profile in _profiles(("LINE_HEAD",)):
        if not profile.assigned_lines.filter(pk=production_line.pk).exists():
            continue
        address = valid_email(profile.user.email)
        if address:
            results.add(address.lower())
    return sorted(results)
