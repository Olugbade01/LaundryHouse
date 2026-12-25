"""
Owner-only account management: creating staff accounts and sending password reset links.
All changes go through these functions; views must not touch User directly.
"""

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record

from .models import User, normalize_email
from .roles import STAFF


def _require_owner(user):
    if not user.has_perm("accounts.change_price"):
        # We re-use the owner check: any owner permission guards this.
        # Using is_owner() avoids a circular import with roles.py.
        from .roles import is_owner
        if not is_owner(user):
            raise PermissionDenied("Only the owner can manage staff accounts.")


@transaction.atomic
def create_staff(actor, *, full_name, email, phone="", request=None):
    """
    Owner only. Creates a Staff-group account with a temporary unusable password.
    A password reset link is sent immediately so the new staff member sets their own password,
    which also verifies their email.
    """
    from .roles import is_owner
    if not is_owner(actor):
        raise PermissionDenied("Only the owner can create staff accounts.")

    email = normalize_email(email)
    if not (full_name or "").strip():
        raise ValidationError("Enter the staff member's full name.")
    if not email:
        raise ValidationError("Enter an email address.")
    if User.objects.filter(email=email).exists():
        raise ValidationError("An account with this email already exists.")

    from apps.core.phones import normalize_phone
    cleaned_phone = ""
    if (phone or "").strip():
        try:
            cleaned_phone = normalize_phone(phone)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    # Unusable password: they must set one via the reset link.
    # email_verified_at is set now so PasswordResetForm (which checks
    # user_can_authenticate) will actually send the setup email.
    # The owner typed the address, so it is trusted from the start.
    staff = User.objects.create_user(
        email,
        password=None,
        full_name=full_name.strip(),
        phone=cleaned_phone,
        email_verified_at=timezone.now(),
    )
    staff.groups.add(Group.objects.get(name=STAFF))
    record("account.staff_created", actor=actor, obj=staff,
           details={"email": email, "full_name": staff.full_name}, request=request)

    from apps.audit.alerts import alert_owner
    alert_owner(
        subject="New staff account created",
        body=(
            f"A new staff account was created by {actor.full_name}.\n\n"
            f"Name: {staff.full_name}\n"
            f"Email: {staff.email}\n\n"
            "Review the staff list if this was unexpected."
        ),
    )

    # Send the password reset / account setup email straight away.
    _send_reset_link(staff, request=request)
    return staff


def send_staff_reset(actor, staff_user, request=None):
    """
    Owner only. Sends a password reset link to a staff member's email.
    Works the same way as the self-service reset: single-use, expiring link.
    """
    from .roles import is_owner
    if not is_owner(actor):
        raise PermissionDenied("Only the owner can send password reset links.")
    if not staff_user.is_active:
        raise ValidationError("This account is deactivated.")
    _send_reset_link(staff_user, request=request)
    record("account.staff_reset_sent", actor=actor, obj=staff_user,
           details={"email": staff_user.email}, request=request)


def _send_reset_link(user, request=None):
    """
    Send a password-setup email directly to `user`.
    Django's PasswordResetForm skips accounts with no usable password, so we
    build the token and send the email ourselves using the same templates.
    """
    from django.contrib.auth.tokens import default_token_generator
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    use_https = request.is_secure() if request else True
    protocol = "https" if use_https else "http"
    domain = request.get_host() if request else settings.SITE_URL.split("//", 1)[-1].rstrip("/")

    context = {
        "email": user.email,
        "domain": domain,
        "site_name": settings.BUSINESS_NAME,
        "uid": urlsafe_base64_encode(force_bytes(user.pk)),
        "user": user,
        "token": default_token_generator.make_token(user),
        "protocol": protocol,
        "business_name": settings.BUSINESS_NAME,
    }
    subject = render_to_string("accounts/emails/password_reset_subject.txt", context).strip()
    body = render_to_string("accounts/emails/password_reset_body.txt", context)
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email])


@transaction.atomic
def deactivate_staff(actor, staff_user, request=None):
    """
    Owner only. Deactivates a staff account without deleting it (FK safety).
    The person can no longer log in.
    """
    from .roles import is_owner
    if not is_owner(actor):
        raise PermissionDenied("Only the owner can deactivate staff accounts.")
    if staff_user == actor:
        raise ValidationError("You can't deactivate your own account here.")
    if not staff_user.is_active:
        raise ValidationError("This account is already deactivated.")
    staff_user.is_active = False
    staff_user.save(update_fields=["is_active"])
    record("account.staff_deactivated", actor=actor, obj=staff_user,
           details={"email": staff_user.email}, request=request)
    return staff_user


@transaction.atomic
def reactivate_staff(actor, staff_user, request=None):
    """Owner only. Re-enables a previously deactivated staff account."""
    from .roles import is_owner
    if not is_owner(actor):
        raise PermissionDenied("Only the owner can reactivate staff accounts.")
    if staff_user.is_active:
        raise ValidationError("This account is already active.")
    staff_user.is_active = True
    staff_user.save(update_fields=["is_active"])
    record("account.staff_reactivated", actor=actor, obj=staff_user,
           details={"email": staff_user.email}, request=request)
    return staff_user
