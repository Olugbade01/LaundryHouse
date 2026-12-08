from django.contrib.auth.backends import ModelBackend

from .models import normalize_email


class VerifiedEmailBackend(ModelBackend):
    """Log in with email + password. Only accounts with a verified email may log in."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        email = normalize_email(username or kwargs.get("email"))
        return super().authenticate(request, username=email, password=password)

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and user.email_verified_at is not None


def credential_email(credentials):
    """
    The email from a login attempt. Django's login form sends it as "email"
    (the USERNAME_FIELD); other callers may send it as "username".
    """
    credentials = credentials or {}
    return normalize_email(credentials.get("email") or credentials.get("username"))


def axes_username(request, credentials):
    """
    The name django-axes counts failures under. It must be the same at failure time
    and at login time, otherwise a lockout is never found. 'Ade@Mail.com' and
    'ade@mail.com' count as one account.
    """
    return credential_email(credentials) or normalize_email(request.POST.get("username"))
