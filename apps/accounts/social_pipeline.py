"""
Custom social-auth pipeline steps for Google OAuth2.

Two steps replace the default user creation:
  1. get_or_create_user  — find an existing account by email, or create a new customer one.
  2. mark_email_verified — Google has verified the email, so set email_verified_at if not set.
"""

from django.utils import timezone

from apps.audit.services import record

from .models import User, normalize_email


def get_or_create_user(backend, details, response, uid, user=None, *args, **kwargs):
    """
    Find an existing account by the Google-verified email address, or create a new
    customer account. Never creates duplicate accounts for the same email.
    """
    if user:
        # Already found by social_user step (returning user via existing social association).
        return {"user": user, "is_new": False}

    email = normalize_email(details.get("email", ""))
    if not email:
        # Google didn't return an email — can't proceed.
        return None

    # Look up an existing account by email.
    try:
        existing = User.objects.get(email=email)
        return {"user": existing, "is_new": False}
    except User.DoesNotExist:
        pass

    # No account found — create a new customer account.
    # Google's name comes as first_name + last_name; fall back to the display name.
    full_name = (
        f"{details.get('first_name', '')} {details.get('last_name', '')}".strip()
        or details.get("fullname", "")
        or email.split("@")[0]
    )
    new_user = User.objects.create_user(
        email=email,
        password=None,          # no password — they log in via Google
        full_name=full_name,
        email_verified_at=timezone.now(),   # Google already verified it
    )
    record("account.google_register", actor=new_user, obj=new_user,
           details={"email": email, "full_name": full_name})
    return {"user": new_user, "is_new": True}


def mark_email_verified(backend, user, is_new=False, *args, **kwargs):
    """
    Google guarantees the email is real. If the account was registered manually but
    never verified (e.g. they abandoned the code step), mark it verified now.
    """
    if user and not user.email_verified_at:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])
