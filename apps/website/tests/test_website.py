"""Public website: shows only what the owner filled in; only the owner can change it."""

from django.test import TestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.catalog.models import Service
from apps.core.testing.factories import make_owner, make_price, make_staff, make_user
from apps.website.models import SiteProfile


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _enable_prices():
    SiteProfile.objects.update_or_create(pk=1, defaults={"show_prices": True})


def _make_service(name, display_order, active=True):
    svc, _ = Service.objects.get_or_create(name=name, defaults={"is_active": active,
                                                                  "display_order": display_order})
    return svc


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------

class PublicPagesTests(TestCase):
    def test_pages_open_for_everyone_with_the_business_name(self):
        for name in ["home", "contact"]:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, "Adewumi LaundryHouse")
                self.assertContains(response, reverse("portal:track"))

    def test_blank_details_are_not_shown(self):
        # Wipe any seeded contact data so the section is truly empty.
        SiteProfile.objects.update_or_create(pk=1, defaults={
            "phone": "", "whatsapp": "", "email": "", "instagram": "",
            "address": "", "opening_hours": "", "map_url": ""})
        response = self.client.get(reverse("home"))
        self.assertNotContains(response, "Visit us")
        self.assertNotContains(response, "Opening hours")

    def test_filled_details_are_shown(self):
        SiteProfile.objects.update_or_create(pk=1, defaults={
            "tagline": "Fresh and clean", "opening_hours": "Mon–Fri: 8am–6pm\nSat: 9am–4pm",
            "phone": "+2348031234567", "whatsapp": "+2348031234567", "address": "1 Test Street"})
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Fresh and clean")
        self.assertContains(response, "Sat: 9am–4pm")
        self.assertContains(response, "0803 123 4567")
        self.assertContains(response, "https://wa.me/2348031234567")


# ---------------------------------------------------------------------------
# Services & Pricing tab switcher
# ---------------------------------------------------------------------------

class ServicesPricingTests(TestCase):

    def setUp(self):
        _enable_prices()
        # Set up two active services in display order.
        self.svc1 = _make_service("Ironing Only", display_order=1)
        self.svc2 = _make_service("Dry Cleaning", display_order=2)
        # One with a price.
        make_price("Shirt", "1500.00", service="Ironing Only")

    def test_bare_url_redirects_to_first_active_service(self):
        response = self.client.get(reverse("prices"))
        self.assertRedirects(response, reverse("service_detail", args=["ironing-only"]),
                             fetch_redirect_response=False)

    def test_first_service_in_display_order_is_the_default(self):
        # Make a service with a lower display_order
        _make_service("Special Care Items", display_order=0)
        response = self.client.get(reverse("prices"))
        self.assertRedirects(response, reverse("service_detail", args=["special-care-items"]),
                             fetch_redirect_response=False)

    def test_active_service_page_loads_with_correct_name(self):
        response = self.client.get(reverse("service_detail", args=["ironing-only"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ironing Only")

    def test_active_service_shows_prices(self):
        response = self.client.get(reverse("service_detail", args=["ironing-only"]))
        self.assertContains(response, "₦1,500.00")
        self.assertContains(response, "Shirt")

    def test_all_active_tabs_appear_on_every_service_page(self):
        response = self.client.get(reverse("service_detail", args=["ironing-only"]))
        self.assertContains(response, "Ironing Only")
        self.assertContains(response, "Dry Cleaning")

    def test_inactive_service_returns_404(self):
        self.svc2.is_active = False
        self.svc2.save()
        response = self.client.get(reverse("service_detail", args=["dry-cleaning"]))
        self.assertEqual(response.status_code, 404)

    def test_inactive_service_does_not_appear_as_tab(self):
        self.svc2.is_active = False
        self.svc2.save()
        response = self.client.get(reverse("service_detail", args=["ironing-only"]))
        self.assertNotContains(response, 'data-slug="dry-cleaning"')

    def test_unknown_slug_returns_404(self):
        response = self.client.get(reverse("service_detail", args=["wash-and-fold"]))
        self.assertEqual(response.status_code, 404)

    def test_xhr_request_returns_panel_fragment_not_full_page(self):
        response = self.client.get(
            reverse("service_detail", args=["ironing-only"]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sv-panel-inner")
        self.assertNotContains(response, "sv-bar")
        self.assertNotContains(response, "<html")

    def test_xhr_and_full_page_contain_same_service_name(self):
        full = self.client.get(reverse("service_detail", args=["ironing-only"]))
        xhr = self.client.get(
            reverse("service_detail", args=["ironing-only"]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertContains(full, "Ironing Only")
        self.assertContains(xhr, "Ironing Only")

    def test_prices_hidden_when_show_prices_is_off(self):
        SiteProfile.objects.update_or_create(pk=1, defaults={"show_prices": False})
        self.assertEqual(self.client.get(reverse("prices")).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("service_detail", args=["ironing-only"])).status_code, 404)


# ---------------------------------------------------------------------------
# Display order — only the owner can change it
# ---------------------------------------------------------------------------

class DisplayOrderTests(TestCase):

    def test_services_appear_in_display_order(self):
        _enable_prices()
        _make_service("Curtains",     display_order=10)
        _make_service("Ironing Only", display_order=1)
        _make_service("Dry Cleaning", display_order=5)
        response = self.client.get(reverse("service_detail", args=["ironing-only"]))
        content = response.content.decode()
        pos_ironing = content.find("ironing-only")
        pos_dry     = content.find("dry-cleaning")
        pos_curtains = content.find("curtains")
        self.assertLess(pos_ironing, pos_dry)
        self.assertLess(pos_dry, pos_curtains)

    def test_owner_can_change_display_order_via_dashboard(self):
        from apps.catalog.services import set_service_display_order
        owner = make_owner()
        svc = _make_service("Ironing Only", display_order=1)
        set_service_display_order(owner, svc, 99)
        svc.refresh_from_db()
        self.assertEqual(svc.display_order, 99)

    def test_non_owner_cannot_change_display_order(self):
        from django.core.exceptions import PermissionDenied
        from apps.catalog.services import set_service_display_order
        staff = make_staff()
        svc = _make_service("Ironing Only", display_order=1)
        with self.assertRaises(PermissionDenied):
            set_service_display_order(staff, svc, 2)


# ---------------------------------------------------------------------------
# Owner editing website details
# ---------------------------------------------------------------------------

class OwnerEditTests(TestCase):
    url = reverse("dashboard:website_edit")

    def data(self, **extra):
        return {"tagline": "Clean clothes", "phone": "0803 123 4567", "whatsapp": "", "email": "",
                "map_url": "", "about": "", "address": "", "opening_hours": "", "instagram": "",
                "show_prices": "", **extra}

    def test_owner_saves_and_it_is_audited(self):
        owner = make_owner()
        self.client.force_login(owner)
        response = self.client.post(self.url, self.data(show_prices="on"))
        self.assertRedirects(response, self.url)
        profile = SiteProfile.load()
        self.assertEqual((profile.tagline, profile.phone, profile.show_prices),
                         ("Clean clothes", "+2348031234567", True))
        self.assertEqual(profile.updated_by, owner)
        self.assertTrue(AuditLog.objects.filter(action="website.update", actor=owner).exists())

    def test_map_link_must_be_https(self):
        self.client.force_login(make_owner())
        response = self.client.post(self.url, self.data(map_url="javascript:alert(1)"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SiteProfile.load().map_url, "")

    def test_staff_and_customers_cannot_edit(self):
        for user in [make_staff(), make_user()]:
            with self.subTest(user=user.email):
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, 403)
                self.assertEqual(self.client.post(self.url, self.data(tagline="Hacked")).status_code, 403)
        self.assertNotEqual(SiteProfile.load().tagline, "Hacked")
