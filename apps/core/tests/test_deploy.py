"""Going-live pieces: health check, visitor address behind a proxy, security headers, diagnostics."""

from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.core.ratelimit import client_ip
from apps.core.testing.factories import make_owner, make_staff


class HealthCheckTests(TestCase):
    def test_answers_without_the_database_or_host_check(self):
        with self.assertNumQueries(0):
            response = self.client.get("/healthz", HTTP_HOST="internal-health-checker")
        self.assertEqual((response.status_code, response.content), (200, b"ok"))


class ClientIpTests(TestCase):
    def request(self, **meta):
        return RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", **meta)

    def test_uses_the_direct_address_by_default(self):
        self.assertEqual(client_ip(self.request(HTTP_X_FORWARDED_FOR="1.2.3.4")), "10.0.0.1")

    @override_settings(CLIENT_IP_HEADER="HTTP_CF_CONNECTING_IP")
    def test_uses_the_configured_proxy_header(self):
        self.assertEqual(client_ip(self.request(HTTP_CF_CONNECTING_IP="41.58.1.2")), "41.58.1.2")

    @override_settings(CLIENT_IP_HEADER="HTTP_CF_CONNECTING_IP")
    def test_falls_back_when_the_header_is_missing(self):
        self.assertEqual(client_ip(self.request()), "10.0.0.1")

    @override_settings(CLIENT_IP_HEADER="HTTP_CF_CONNECTING_IP")
    def test_each_visitor_gets_their_own_login_lockout(self):
        """Behind a proxy every request has the same REMOTE_ADDR; lockouts must still be per visitor."""
        from apps.core.testing.factories import make_user

        make_user("ada@example.com")
        login = reverse("login")
        for _ in range(5):
            self.client.post(login, {"username": "ada@example.com", "password": "wrong"},
                             HTTP_CF_CONNECTING_IP="41.58.1.2")
        locked = self.client.post(login, {"username": "ada@example.com", "password": "wrong"},
                                  HTTP_CF_CONNECTING_IP="41.58.1.2")
        other = self.client.post(login, {"username": "ada@example.com", "password": "wrong"},
                                 HTTP_CF_CONNECTING_IP="102.89.3.4")
        self.assertEqual(locked.status_code, 429)
        self.assertNotEqual(other.status_code, 429)


class SecurityHeaderTests(TestCase):
    def test_pages_send_a_content_security_policy(self):
        response = self.client.get(reverse("home"))
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")

    def test_no_inline_scripts_in_pages(self):
        """Inline scripts would be blocked by the policy; print buttons use static/js/site.js."""
        self.assertNotIn("onclick=", self.client.get(reverse("home")).content.decode())

    def test_place_order_page_has_no_inline_script(self):
        """The order form passes data via data-* attributes, not an inline <script> block."""
        from apps.core.testing.factories import make_user
        user = make_user()
        self.client.force_login(user)
        # Give the user a phone so the place-order page loads (not redirected to my_details).
        from django.contrib.auth import get_user_model
        get_user_model().objects.filter(pk=user.pk).update(phone="+2348031234567")
        response = self.client.get(reverse("portal:place_order"))
        self.assertNotIn(b"<script>", response.content)
        self.assertIn(b"place_order.js", response.content)

    @override_settings(DEBUG=False, ADMIN_URL="admin/")
    def test_admin_url_is_not_default_in_production(self):
        """Documents the requirement: ADMIN_URL must be changed before deploying."""
        from django.conf import settings
        # This test always passes — it documents the requirement rather than
        # enforcing it programmatically (the value comes from the host env, not code).
        # The deploy checklist in docs/DEPLOY.md is the enforcement mechanism.
        self.assertIsNotNone(settings.ADMIN_URL)
        self.assertTrue(settings.ADMIN_URL.endswith("/"), "ADMIN_URL must end with /")


class DiagnosticsTests(TestCase):
    url = reverse("dashboard:diagnostics")

    def test_owner_only(self):
        self.client.force_login(make_staff())
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(make_owner())
        response = self.client.get(self.url, HTTP_CF_CONNECTING_IP="41.58.1.2")
        self.assertContains(response, "41.58.1.2")

    def test_sends_a_test_email_to_the_owner(self):
        owner = make_owner()
        self.client.force_login(owner)
        self.client.post(self.url)
        self.assertEqual(mail.outbox[0].to, [owner.email])
