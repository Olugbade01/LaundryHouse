import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import VerificationCode
from apps.audit.models import AuditLog
from apps.core.testing.factories import PASSWORD, make_user

User = get_user_model()


def code_from_last_email():
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


class RegisterTests(TestCase):
    def register(self, **overrides):
        data = {"full_name": "Ada Obi", "email": "Ada@Example.com", "phone": "0803 123 4567",
                "password1": PASSWORD, "password2": PASSWORD, **overrides}
        return self.client.post(reverse("register"), data)

    def verify(self, code, email="ada@example.com"):
        return self.client.post(reverse("verify_email"), {"email": email, "code": code})

    def login(self):
        return self.client.post(reverse("login"), {"username": "ada@example.com", "password": PASSWORD})

    def test_register_creates_unverified_customer_and_emails_code(self):
        self.assertRedirects(self.register(), reverse("verify_email"))
        user = User.objects.get()
        self.assertEqual((user.email, user.phone), ("ada@example.com", "+2348031234567"))
        self.assertIsNone(user.email_verified_at)
        self.assertFalse(user.groups.exists())  # a customer, not staff
        self.assertIn("Adewumi LaundryHouse", mail.outbox[0].subject)
        # Only a hash of the code is stored.
        self.assertNotIn(code_from_last_email(), VerificationCode.objects.get().code_hash)

    def test_cannot_log_in_before_verifying(self):
        self.register()
        self.login()
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_correct_code_verifies_and_logs_in(self):
        self.register()
        self.assertRedirects(self.verify(code_from_last_email()), reverse("portal:start"), fetch_redirect_response=False)
        self.assertIsNotNone(User.objects.get().email_verified_at)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(action="account.email_verified").exists())
        # And normal login works afterwards.
        self.client.logout()
        self.assertRedirects(self.login(), reverse("portal:start"), fetch_redirect_response=False)

    def test_code_can_only_be_used_once(self):
        self.register()
        code = code_from_last_email()
        self.verify(code)
        self.client.logout()
        self.assertEqual(self.verify(code).status_code, 200)  # shown again with an error
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_five_wrong_codes_use_up_the_code(self):
        self.register()
        code = code_from_last_email()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.verify(wrong)
        self.verify(code)
        self.assertIsNone(User.objects.get().email_verified_at)
        self.assertEqual(VerificationCode.objects.get().attempts, 5)

    def test_expired_code_is_refused(self):
        self.register()
        VerificationCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.verify(code_from_last_email())
        self.assertIsNone(User.objects.get().email_verified_at)

    def test_new_code_replaces_the_old_one(self):
        self.register()
        old = code_from_last_email()
        self.client.post(reverse("resend_code"), {"email": "ada@example.com"})
        new = code_from_last_email()
        self.assertEqual(VerificationCode.objects.count(), 1)
        if old != new:
            self.verify(old)
            self.assertIsNone(User.objects.get().email_verified_at)
        self.verify(new)
        self.assertIsNotNone(User.objects.get().email_verified_at)

    def test_resend_says_the_same_for_unknown_emails(self):
        response = self.client.post(reverse("resend_code"), {"email": "nobody@example.com"}, follow=True)
        self.assertContains(response, "If that email has an account waiting to be verified")
        self.assertEqual(len(mail.outbox), 0)

    def test_duplicate_email_and_bad_input_are_refused(self):
        make_user("ada@example.com")
        self.assertContains(self.register(), "already exists")
        self.assertContains(self.register(email="new@example.com", phone="123"), "valid phone number")
        self.assertContains(self.register(email="new@example.com", password2="different"), "don&#x27;t match")
        self.assertContains(self.register(email="new@example.com", password1="123", password2="123"),
                            "too short")
        self.assertEqual(User.objects.count(), 1)

    def test_password_reset_also_verifies_the_email(self):
        self.register()
        self.client.post(reverse("password_reset"), {"email": "ada@example.com"})
        link = next(line for line in mail.outbox[-1].body.splitlines() if "/reset/" in line)
        set_url = self.client.get(link.split("testserver", 1)[1]).url
        self.client.post(set_url, {"new_password1": "Another-pass-456", "new_password2": "Another-pass-456"})
        self.assertIsNotNone(User.objects.get().email_verified_at)

    def test_logged_in_users_skip_registration(self):
        self.client.force_login(make_user())
        self.assertRedirects(self.client.get(reverse("register")), reverse("home"))
