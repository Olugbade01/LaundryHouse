"""Customer sign-up, email verification, and staff/owner WhatsApp OTP."""

import secrets
from datetime import timedelta
from urllib.parse import quote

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
WHATSAPP_OTP_LIFETIME = timedelta(minutes=10)
WRONG_CODE = "That code is not right or has expired. Check the latest message, or request a new code."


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
    if "phone" in changed:
        from django.db import transaction as _tx
        _tx.on_commit(lambda: send_security_alert(user, "phone_changed"))
    return user


def send_security_alert(user, event: str):
    """
    Email the user when something security-sensitive changes on their account.
    `event` is one of: 'password_reset', 'phone_changed', 'email_changed'.
    Failures are logged but never raise — a broken email provider must not block
    the underlying action.
    """
    import logging
    log = logging.getLogger(__name__)
    subjects = {
        "password_reset": f"Your {settings.BUSINESS_NAME} password was changed",
        "phone_changed": f"Your {settings.BUSINESS_NAME} phone number was updated",
        "email_changed": f"Your {settings.BUSINESS_NAME} email address was updated",
    }
    bodies = {
        "password_reset": (
            f"Hello {user.full_name},\n\n"
            f"Your password for {settings.BUSINESS_NAME} was just changed.\n\n"
            "If you made this change, you can ignore this message.\n"
            "If you did not change your password, contact us immediately.\n\n"
            f"{settings.BUSINESS_NAME}"
        ),
        "phone_changed": (
            f"Hello {user.full_name},\n\n"
            f"Your phone number on {settings.BUSINESS_NAME} was just updated.\n\n"
            "If you made this change, you can ignore this message.\n"
            "If you did not make this change, contact us immediately.\n\n"
            f"{settings.BUSINESS_NAME}"
        ),
        "email_changed": (
            f"Hello {user.full_name},\n\n"
            f"Your email address on {settings.BUSINESS_NAME} was just updated.\n\n"
            "If you made this change, you can ignore this message.\n"
            "If you did not make this change, contact us immediately.\n\n"
            f"{settings.BUSINESS_NAME}"
        ),
    }
    subject = subjects.get(event, f"Security notice from {settings.BUSINESS_NAME}")
    body = bodies.get(event, f"A security-relevant change was made to your account on {settings.BUSINESS_NAME}.")
    try:
        send_mail(subject, body, None, [user.email])
    except Exception:
        log.exception("Security alert email failed for user %s event %s", user.pk, event)


# ---------- WhatsApp OTP (staff and owner login) ----------

def send_whatsapp_otp(user):
    """
    Issue a fresh 6-digit OTP for a staff/owner login attempt. Replaces any unused
    earlier OTP for this user. Returns the wa.me link the browser should open.
    If the user has no WhatsApp number recorded, raises ValidationError.
    """
    whatsapp = user.phone  # staff/owner phones are required at account creation
    if not whatsapp:
        raise ValidationError(
            "No WhatsApp number is on your account. Ask the owner to add one before you can log in."
        )
    code = f"{secrets.randbelow(10 ** 6):06d}"
    with transaction.atomic():
        user.verification_codes.filter(
            channel=VerificationCode.WHATSAPP, used_at__isnull=True
        ).delete()
        VerificationCode.objects.create(
            user=user,
            channel=VerificationCode.WHATSAPP,
            code_hash=make_password(code),
            expires_at=timezone.now() + WHATSAPP_OTP_LIFETIME,
        )
    text = (
        f"Your {settings.BUSINESS_NAME} login code is: {code}\n"
        f"It expires in {int(WHATSAPP_OTP_LIFETIME.total_seconds() // 60)} minutes.\n"
        "If you did not try to log in, contact the owner immediately."
    )
    digits = "".join(c for c in whatsapp if c.isdigit())
    return f"https://wa.me/{digits}?text={quote(text)}"


def verify_whatsapp_otp(user_id, code, request=None):
    """
    Check the WhatsApp OTP for the given user. Returns the user on success, raises
    ValidationError on failure. Counts failed attempts (max 5) like email codes.
    """
    with transaction.atomic():
        try:
            user = User.objects.get(pk=user_id, is_active=True)
        except User.DoesNotExist:
            raise ValidationError(WRONG_CODE)

        entry = (
            VerificationCode.objects.select_for_update()
            .filter(user=user, channel=VerificationCode.WHATSAPP, used_at__isnull=True)
            .first()
        )
        ok = False
        if entry and entry.is_usable():
            entry.attempts += 1
            ok = check_password((code or "").strip(), entry.code_hash)
            if ok:
                entry.used_at = timezone.now()
            entry.save(update_fields=["attempts", "used_at"])

    if not ok:
        raise ValidationError(WRONG_CODE)
    record("auth.whatsapp_otp_verified", actor=user, obj=user, request=request)
    return user


def enforce_single_session(user, new_session_key):
    """
    For the owner: delete the previous session so the old device is logged out,
    then record the new session key. No-op for non-owner users.
    """
    from apps.accounts.roles import is_owner

    if not is_owner(user):
        return
    old_key = user.active_session_key
    if old_key and old_key != new_session_key:
        from django.contrib.sessions.backends.db import SessionStore
        try:
            SessionStore(old_key).delete()
        except Exception:
            pass  # already expired — that's fine
    user.active_session_key = new_session_key
    user.save(update_fields=["active_session_key"])
