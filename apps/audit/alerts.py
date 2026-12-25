"""
Owner alerts for security and business events. Sends an email to every active owner.
Called inside service transactions; email is sent via on_commit so it doesn't block
the transaction and doesn't send if the transaction rolls back.
"""
import logging

from django.conf import settings
from django.db import transaction

log = logging.getLogger(__name__)


def _owner_emails():
    """Email addresses of all active owners."""
    try:
        from django.contrib.auth import get_user_model
        from apps.accounts.roles import OWNER
        User = get_user_model()
        return list(
            User.objects.filter(groups__name=OWNER, is_active=True, email_verified_at__isnull=False)
            .values_list("email", flat=True)
        )
    except Exception:
        log.exception("alert_owner: could not fetch owner emails")
        return []


def alert_owner(subject: str, body: str):
    """
    Email every active owner with the given subject and body.
    Scheduled via on_commit so it never blocks the calling transaction
    and is not sent if the transaction rolls back.
    Safe to call from anywhere inside a transaction.atomic() block.
    """
    def _send():
        from django.core.mail import send_mail
        recipients = _owner_emails()
        if not recipients:
            return
        try:
            send_mail(
                subject=f"[{settings.BUSINESS_NAME}] {subject}",
                message=body,
                from_email=None,
                recipient_list=recipients,
                fail_silently=True,
            )
        except Exception:
            log.exception("alert_owner email failed: %s", subject)

    try:
        transaction.on_commit(_send)
    except Exception:
        # on_commit fails outside a transaction (e.g. in tests with no DB).
        log.debug("alert_owner: on_commit not available, skipping alert: %s", subject)
