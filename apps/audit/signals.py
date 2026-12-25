"""Write login activity to the audit log."""

from axes.signals import user_locked_out
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from apps.accounts.backends import credential_email
from apps.accounts.models import normalize_email

from .services import record


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    record("auth.login", actor=user, obj=user, request=request)


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    # Only the email typed is kept, never the password.
    record("auth.login_failed", details={"email": credential_email(credentials)}, request=request)


@receiver(user_locked_out)
def on_locked_out(sender, request, username, ip_address, **kwargs):
    record("auth.locked_out", details={"email": normalize_email(username)}, request=request)


@receiver(user_locked_out)
def on_locked_out_alert(sender, request, username, ip_address, **kwargs):
    """Email the owner when an account is locked out."""
    import logging
    from django.conf import settings
    from django.core.mail import send_mail
    _log = logging.getLogger(__name__)
    email = normalize_email(username) if username else "unknown"
    ip = ip_address or "unknown"
    try:
        from django.contrib.auth import get_user_model
        from apps.accounts.roles import OWNER
        User = get_user_model()
        recipients = list(
            User.objects.filter(groups__name=OWNER, is_active=True)
            .values_list("email", flat=True)
        )
        if recipients:
            send_mail(
                subject=f"[{settings.BUSINESS_NAME}] Login lockout alert",
                message=(
                    f"An account was locked out after too many failed login attempts.\n\n"
                    f"Email: {email}\nIP: {ip}\n\n"
                    "The lockout clears after 15 minutes.\n"
                    "Check the audit log if this is unexpected."
                ),
                from_email=None,
                recipient_list=recipients,
                fail_silently=True,
            )
    except Exception:
        _log.exception("lockout alert email failed")
