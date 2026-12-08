"""Customer sign-up and email verification."""

import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from apps.audit.services import record

from .models import User, VerificationCode, normalize_email

CODE_LIFETIME = timedelta(minutes=15)
WRONG_CODE = "That code is not right or has expired. Check the latest email, or request a new code."


@transaction.atomic
def register_customer(*, full_name, email, password, phone="", request=None):
    """Create an unverified customer account and email them a code. They can't log in until verified."""
    email = normalize_email(email)
    if User.objects.filter(email=email).exists():
        raise ValidationError("An account with this email already exists. Log in, or reset your password.")
    user = User.objects.create_user(email, password, full_name=full_name.strip(), phone=phone)
    record("account.register", actor=user, obj=user, request=request)
    send_email_code(user)
    return user


def send_email_code(user):
    """Replace any earlier unused code with a new one and email it."""
    code = f"{secrets.randbelow(10**6):06d}"
    with transaction.atomic():
        user.verification_codes.filter(used_at__isnull=True).delete()
        VerificationCode.objects.create(user=user, code_hash=make_password(code),
                                        expires_at=timezone.now() + CODE_LIFETIME)
    context = {"user": user, "code": code, "business_name": settings.BUSINESS_NAME,
               "minutes": int(CODE_LIFETIME.total_seconds() // 60)}
    send_mail(
        subject=render_to_string("accounts/emails/verify_code_subject.txt", context).strip(),
        message=render_to_string("accounts/emails/verify_code_body.txt", context),
        from_email=None,  # DEFAULT_FROM_EMAIL
        recipient_list=[user.email],
    )


def resend_email_code(email):
    """Send a new code if this email has an unverified account. Says nothing either way."""
    user = User.objects.filter(email=normalize_email(email), is_active=True,
                               email_verified_at__isnull=True).first()
    if user:
        send_email_code(user)


def verify_email_code(email, code, request=None):
    """Mark the email verified if the code is right. Returns the user, or raises ValidationError."""
    with transaction.atomic():
        user = User.objects.filter(email=normalize_email(email), is_active=True).first()
        entry = (VerificationCode.objects.select_for_update()
                 .filter(user=user, channel=VerificationCode.EMAIL, used_at__isnull=True).first()
                 if user else None)
        ok = False
        if entry and entry.is_usable():
            # Count the attempt first. It is saved even if the code is wrong (we raise only
            # after this block commits).
            entry.attempts += 1
            ok = check_password((code or "").strip(), entry.code_hash)
            if ok:
                entry.used_at = timezone.now()
            entry.save(update_fields=["attempts", "used_at"])
        if ok:
            user.email_verified_at = user.email_verified_at or timezone.now()
            user.save(update_fields=["email_verified_at"])
            record("account.email_verified", actor=user, obj=user, request=request)
    if not ok:
        raise ValidationError(WRONG_CODE)
    return user


def update_my_details(user, *, full_name, phone, request=None):
    """A customer changes their own name or phone. Audit-logged (the phone is used for order matching)."""
    old = {"full_name": user.full_name, "phone": user.phone}
    user.full_name = full_name.strip()
    user.phone = phone
    user.save(update_fields=["full_name", "phone"])
    new = {"full_name": user.full_name, "phone": user.phone}
    changed = {k: [old[k], new[k]] for k in old if old[k] != new[k]}
    if changed:
        record("account.details_changed", actor=user, obj=user, details=changed, request=request)
    return user
