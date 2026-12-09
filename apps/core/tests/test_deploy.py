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
