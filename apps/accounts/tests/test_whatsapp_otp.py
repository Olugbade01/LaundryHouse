"""
Tests for WhatsApp OTP login (staff and owner) and owner single-session enforcement.
"""

from contextlib import contextmanager
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import VerificationCode
from apps.accounts.views import PENDING_OTP_KEY
from apps.audit.models import AuditLog
from apps.core.testing.factories import PASSWORD, make_owner, make_staff, make_user

User = get_user_model()

# The code our patches always produce; makes tests fast and deterministic.
FIXED_CODE = "123456"
FIXED_RANDBELOW = int(FIXED_CODE)  # 123456


@contextmanager
def fixed_otp():
    """Patch secrets.randbelow so the OTP is always FIXED_CODE."""
    with patch("apps.accounts.services.secrets.randbelow", return_value=FIXED_RANDBELOW):
        yield


def _with_phone(user, phone="+2348031234567"):
    user.phone = phone
    user.save(update_fields=["phone"])
    return user


def _make_owner():
    return _with_phone(make_owner())


def _make_staff():
    return _with_phone(make_staff(), "+2348031234568")


class WhatsAppOTPFlowTest(TestCase):
    """Login flow: password → OTP page → full login."""

    def setUp(self):
        self.owner = _make_owner()
        self.staff = _make_staff()

    def _post_login(self, user):
        with fixed_otp():
            return self.client.post(
                reverse("login"), {"username": user.email, "password": PASSWORD}
            )

    # --- redirection ---

    def test_owner_login_redirects_to_otp_page(self):
        resp = self._post_login(self.owner)
        self.assertRedirects(resp, reverse("staff_otp"), fetch_redirect_response=False)

    def test_staff_login_redirects_to_otp_page(self):
        resp = self._post_login(self.staff)
        self.assertRedirects(resp, reverse("staff_otp"), fetch_redirect_response=False)

    def test_customer_login_skips_otp(self):
        customer = make_user()
        resp = self.client.post(
            reverse("login"), {"username": customer.email, "password": PASSWORD}
        )
        self.assertNotEqual(resp.url, reverse("staff_otp"))

    # --- OTP creation ---

    def test_otp_code_is_created_for_staff(self):
        self._post_login(self.staff)
        self.assertTrue(
            VerificationCode.objects.filter(
                user=self.staff, channel=VerificationCode.WHATSAPP, used_at__isnull=True
            ).exists()
        )

    def test_pending_uid_stored_in_session(self):
        self._post_login(self.owner)
        self.assertEqual(self.client.session[PENDING_OTP_KEY], self.owner.pk)

    # --- OTP verification ---

    def test_correct_otp_completes_login(self):
        self._post_login(self.owner)
        resp = self.client.post(reverse("staff_otp"), {"code": FIXED_CODE})
        self.assertNotEqual(resp.status_code, 200)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.owner.pk)

    def test_wrong_otp_shows_error(self):
        self._post_login(self.owner)
        resp = self.client.post(reverse("staff_otp"), {"code": "000000"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_pending_uid_cleared_after_successful_otp(self):
        self._post_login(self.owner)
        self.client.post(reverse("staff_otp"), {"code": FIXED_CODE})
        self.assertNotIn(PENDING_OTP_KEY, self.client.session)

    def test_otp_page_without_pending_uid_redirects_to_login(self):
        resp = self.client.get(reverse("staff_otp"))
        self.assertRedirects(resp, reverse("login"), fetch_redirect_response=False)

    # --- resend ---

    def test_resend_otp_replaces_code(self):
        self._post_login(self.owner)
        with fixed_otp():
            self.client.post(reverse("resend_staff_otp"))
        # Exactly one unused code remains after the resend.
        self.assertEqual(
            VerificationCode.objects.filter(
                user=self.owner, channel=VerificationCode.WHATSAPP, used_at__isnull=True
            ).count(),
            1,
        )

    # --- audit log ---

    def test_otp_sent_audit_logged(self):
        self._post_login(self.owner)
        self.assertTrue(AuditLog.objects.filter(action="auth.whatsapp_otp_sent").exists())

    def test_otp_verified_audit_logged(self):
        self._post_login(self.owner)
        self.client.post(reverse("staff_otp"), {"code": FIXED_CODE})
        self.assertTrue(AuditLog.objects.filter(action="auth.whatsapp_otp_verified").exists())

    # --- wa.me link ---

    def test_wa_link_in_otp_page_context(self):
        self._post_login(self.owner)
        resp = self.client.get(reverse("staff_otp"))
        self.assertIn("wa_link", resp.context)
        self.assertIn("wa.me", resp.context["wa_link"])

    # --- no phone ---

    def test_staff_without_phone_cannot_pass_login(self):
        no_phone_staff = make_staff(email="noPhone@example.com")
        # phone is blank by default from make_staff
        resp = self.client.post(
            reverse("login"), {"username": no_phone_staff.email, "password": PASSWORD}
        )
        # Should stay on the login page (not redirect to OTP).
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(PENDING_OTP_KEY, self.client.session)


class SingleSessionTest(TestCase):
    """Owner may only have one active session at a time."""

    def setUp(self):
        self.owner = _make_owner()

    def _full_login(self, client=None):
        if client is None:
            client = self.client
        with fixed_otp():
            client.post(
                reverse("login"), {"username": self.owner.email, "password": PASSWORD}
            )
        client.post(reverse("staff_otp"), {"code": FIXED_CODE})

    def test_session_key_stored_on_owner_after_login(self):
        self._full_login()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.active_session_key, self.client.session.session_key)

    def test_second_login_invalidates_first_session(self):
        self._full_login()
        first_session_key = self.client.session.session_key

        client2 = self.client_class()
        self._full_login(client=client2)

        store = SessionStore(first_session_key)
        self.assertFalse(store.exists(first_session_key))

    def test_first_device_redirected_to_login_after_second_login(self):
        self._full_login()

        client2 = self.client_class()
        self._full_login(client=client2)

        # The first client's next request hits SingleSessionMiddleware and is logged out.
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)

    def test_single_session_does_not_affect_staff(self):
        """Staff can hold multiple simultaneous sessions."""
        staff = _make_staff()
        client1 = self.client_class()
        client2 = self.client_class()

        for client in (client1, client2):
            with fixed_otp():
                client.post(
                    reverse("login"), {"username": staff.email, "password": PASSWORD}
                )
            client.post(reverse("staff_otp"), {"code": FIXED_CODE})

        self.assertIn("_auth_user_id", client1.session)
        self.assertIn("_auth_user_id", client2.session)

    def test_active_session_key_not_set_for_staff(self):
        staff = _make_staff()
        client = self.client_class()
        with fixed_otp():
            client.post(
                reverse("login"), {"username": staff.email, "password": PASSWORD}
            )
        client.post(reverse("staff_otp"), {"code": FIXED_CODE})
        staff.refresh_from_db()
        self.assertEqual(staff.active_session_key, "")
