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
