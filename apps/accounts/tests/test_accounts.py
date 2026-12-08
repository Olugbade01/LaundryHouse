from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import OWNER, STAFF, is_owner, is_shop_staff, owner_required
from apps.audit.models import AuditLog

User = get_user_model()
PASSWORD = "a-Strong-pass-123"


def make_user(email="ade@example.com", verified=True, group=None):
    user = User.objects.create_user(
        email, PASSWORD, full_name="Ade Bello",
        email_verified_at=timezone.now() if verified else None,
    )
    if group:
        user.groups.add(group_named(group))
    return user


def group_named(name):
    from django.contrib.auth.models import Group
    return Group.objects.get(name=name)


class UserModelTests(TestCase):
    def test_email_is_stored_lower_case(self):
        self.assertEqual(make_user("Ade@Example.COM").email, "ade@example.com")

    def test_superuser_counts_as_verified(self):
        owner = User.objects.create_superuser("owner@example.com", PASSWORD, full_name="Owner")
        self.assertTrue(owner.is_email_verified)


class LoginTests(TestCase):
    def login(self, email, password=PASSWORD):
        return self.client.post(reverse("login"), {"username": email, "password": password})

    def test_verified_user_can_log_in_with_any_email_case(self):
        make_user()
        response = self.login("ADE@example.com")
        self.assertRedirects(response, reverse("portal:start"), fetch_redirect_response=False)
        self.assertTrue(AuditLog.objects.filter(action="auth.login").exists())

    def test_unverified_user_cannot_log_in(self):
        make_user(verified=False)
        response = self.login("ade@example.com")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_lockout_after_five_failures(self):
        make_user()
        for _ in range(5):
            self.login("ade@example.com", "wrong")
        # Even the right password is refused while locked out.
        response = self.login("ade@example.com")
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(action="auth.locked_out").exists())
        failed = AuditLog.objects.filter(action="auth.login_failed")
        self.assertGreaterEqual(failed.count(), 5)
        self.assertEqual(failed.first().details, {"email": "ade@example.com"})

    def test_lockout_ignores_email_capitals(self):
        make_user()
        for email in ["Ade@example.com", "ADE@EXAMPLE.COM", "ade@Example.com", "aDe@example.com",
                      "ade@example.COM"]:
            self.login(email, "wrong")
        self.assertEqual(self.login("ade@example.com").status_code, 429)

    def test_other_accounts_are_not_locked(self):
        make_user()
        make_user("bola@example.com")
        for _ in range(5):
            self.login("ade@example.com", "wrong")
        self.assertRedirects(self.login("bola@example.com"), reverse("portal:start"), fetch_redirect_response=False)


class PasswordResetTests(TestCase):
    def request_reset(self, email):
        return self.client.post(reverse("password_reset"), {"email": email})

    def test_same_response_whether_or_not_account_exists(self):
        make_user()
        known = self.request_reset("ade@example.com")
        unknown = self.request_reset("nobody@example.com")
        self.assertRedirects(known, reverse("password_reset_done"))
        self.assertRedirects(unknown, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Adewumi LaundryHouse", mail.outbox[0].subject)

    def test_rate_limited_per_email(self):
        make_user()
        for _ in range(3):
            self.assertEqual(self.request_reset("ade@example.com").status_code, 302)
        self.assertEqual(self.request_reset("ade@example.com").status_code, 429)
        self.assertEqual(len(mail.outbox), 3)

    def test_reset_link_works_once_and_is_audited(self):
        make_user()
        self.request_reset("ade@example.com")
        link = next(line for line in mail.outbox[0].body.splitlines() if "/reset/" in line)
        path = link.split("testserver", 1)[1]
        set_password_url = self.client.get(path).url  # Django swaps the token for a session
        new = {"new_password1": "Another-pass-456", "new_password2": "Another-pass-456"}
        self.assertRedirects(self.client.post(set_password_url, new), reverse("password_reset_complete"))
        self.assertTrue(AuditLog.objects.filter(action="auth.password_reset").exists())
        # The same link cannot be used again.
        response = self.client.get(path, follow=True)
        self.assertFalse(response.context["validlink"])


class RoleTests(TestCase):
    def test_owner_has_owner_only_permissions(self):
        owner = make_user("owner@example.com", group=OWNER)
        staff = make_user("staff@example.com", group=STAFF)
        for perm in ["cancel_order", "issue_refund", "reverse_transaction", "change_price",
                     "edit_paid_order_items", "approve_collection_with_balance"]:
            self.assertTrue(owner.has_perm(f"accounts.{perm}"), perm)
            self.assertFalse(staff.has_perm(f"accounts.{perm}"), perm)
        self.assertTrue(staff.has_perm("accounts.approve_guest_link"))

    def test_role_checks(self):
        owner = make_user("owner@example.com", group=OWNER)
        staff = make_user("staff@example.com", group=STAFF)
        customer = make_user("customer@example.com")
        self.assertTrue(is_owner(owner) and is_shop_staff(owner))
        self.assertTrue(is_shop_staff(staff) and not is_owner(staff))
        self.assertFalse(is_shop_staff(customer) or is_owner(customer))

    def test_owner_required_decorator(self):
        view = owner_required(lambda request: HttpResponse("ok"))
        request = RequestFactory().get("/")
        request.user = make_user("staff@example.com", group=STAFF)
        with self.assertRaises(PermissionDenied):
            view(request)
        request.user = AnonymousUser()
        self.assertEqual(view(request).status_code, 302)  # sent to login
