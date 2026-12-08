"""Public website: shows only what the owner filled in; only the owner can change it."""

from django.test import TestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.core.testing.factories import make_owner, make_service, make_staff, make_user
from apps.website.models import SiteProfile


class PublicPagesTests(TestCase):
    def test_pages_open_for_everyone_with_the_business_name(self):
        for name in ["home", "contact"]:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, "Adewumi LaundryHouse")
                self.assertContains(response, reverse("portal:track"))

    def test_blank_details_are_not_shown(self):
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

    def test_prices_are_hidden_until_the_owner_turns_them_on(self):
        make_service("Shirt", "500")
        self.assertEqual(self.client.get(reverse("prices")).status_code, 404)
        SiteProfile.objects.update_or_create(pk=1, defaults={"show_prices": True})
        response = self.client.get(reverse("prices"))
        self.assertContains(response, "Shirt")
        self.assertContains(response, "₦500.00")

    def test_inactive_services_are_not_listed(self):
        SiteProfile.objects.update_or_create(pk=1, defaults={"show_prices": True})
        make_service("Old service", "100", active=False)
        self.assertNotContains(self.client.get(reverse("prices")), "Old service")


class OwnerEditTests(TestCase):
    url = reverse("dashboard:website_edit")

    def data(self, **extra):
        return {"tagline": "Clean clothes", "phone": "0803 123 4567", "whatsapp": "", "email": "",
                "map_url": "", "about": "", "address": "", "opening_hours": "", **extra}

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
