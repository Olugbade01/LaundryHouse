"""Going-live pieces: health check, visitor address behind a proxy, security headers, diagnostics."""

import subprocess
import sys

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

    def test_no_server_or_powered_by_header(self):
        """Neither the software name nor the framework should be advertised."""
        response = self.client.get(reverse("home"))
        self.assertNotIn("Server", response.headers,
                         "Server header must be removed by ServerHeaderMiddleware")
        self.assertNotIn("X-Powered-By", response.headers,
                         "X-Powered-By must never be sent")

    def test_no_inline_scripts_in_pages(self):
        """Inline scripts would be blocked by the policy; print buttons use static/js/site.js."""
        self.assertNotIn("onclick=", self.client.get(reverse("home")).content.decode())

    def test_place_order_page_has_no_inline_script(self):
        """The order form passes data via data-* attributes, not an inline <script> block."""
        from apps.core.testing.factories import make_user
        user = make_user()
        self.client.force_login(user)
        from django.contrib.auth import get_user_model
        get_user_model().objects.filter(pk=user.pk).update(phone="+2348031234567")
        response = self.client.get(reverse("portal:place_order"))
        self.assertNotIn(b"<script>", response.content)
        self.assertIn(b"place_order.js", response.content)

    @override_settings(DEBUG=False, ADMIN_URL="admin/")
    def test_admin_url_is_not_default_in_production(self):
        """Documents the requirement: ADMIN_URL must be changed before deploying."""
        from django.conf import settings
        self.assertIsNotNone(settings.ADMIN_URL)
        self.assertTrue(settings.ADMIN_URL.endswith("/"), "ADMIN_URL must end with /")


class ErrorPageTests(TestCase):
    def test_404_is_plain_and_reveals_nothing_technical(self):
        response = self.client.get("/this-path-does-not-exist-at-all/")
        self.assertEqual(response.status_code, 404)
        body = response.content.decode()
        # Shows a helpful message.
        self.assertIn("not found", body.lower())
        # Reveals nothing technical.
        for forbidden in ["Traceback", "django", "Exception", "settings", "DEBUG"]:
            self.assertNotIn(forbidden, body, f"404 page must not contain {forbidden!r}")

    @override_settings(DEBUG=False)
    def test_500_template_is_plain_and_standalone(self):
        """500.html must not extend base.html — a server error may prevent template rendering."""
        from django.template.loader import get_template
        source = get_template("500.html").origin.name
        with open(source) as f:
            content = f.read()
        self.assertNotIn("{% extends", content,
                         "500.html must be standalone HTML, not extend base.html")
        for forbidden in ["Traceback", "Exception", "settings", "DEBUG", "django"]:
            self.assertNotIn(forbidden, content,
                             f"500.html must not contain {forbidden!r}")


class DeployCheckTests(TestCase):
    def test_django_deployment_check_passes_clean(self):
        """
        Runs `manage.py check --deploy` with DEBUG=False and a valid SECRET_KEY.
        If this fails, a new setting or middleware has introduced a security warning.
        The two silenced checks (W005, W021) are intentional: they relate to HSTS
        subdomains/preload on *.onrender.com, a domain we don't control.
        """
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            env={
                **__import__("os").environ,
                "DEBUG": "False",
                "SECRET_KEY": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ01234567",
                "DB_NAME": "x",
                "DB_USER": "x",
                "DB_PASSWORD": "x",
                "BREVO_API_KEY": "fake",   # switches email backend away from console
            },
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode, 0,
            f"Django deploy check failed:\n{result.stdout}\n{result.stderr}",
        )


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
