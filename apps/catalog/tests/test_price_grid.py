"""Tests for the bulk price grid: view permissions, save logic, formula, history endpoint."""

import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import Price, PriceChange
from apps.core.testing.factories import make_order, make_owner, make_staff, make_price


class PriceGridViewTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.staff = make_staff()
        self.price = make_price(name="Shirt", service="Ironing Only", price="500.00")

    # 1. Staff sees read-only grid (no pg-cell inputs)
    def test_staff_sees_readonly_grid(self):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("dashboard:service_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b'class="pg-cell"', resp.content)

    # 2. Owner sees editable grid (pg-cell inputs present)
    def test_owner_sees_editable_grid(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("dashboard:service_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'pg-cell', resp.content)

    # 3. Bulk save creates new prices
    def test_bulk_save_creates_new_prices(self):
        from apps.catalog.models import ItemType, Service

        it1, _ = ItemType.objects.get_or_create(name="Trouser")
        it2, _ = ItemType.objects.get_or_create(name="Duvet")
        svc, _ = Service.objects.get_or_create(name="Dry Cleaning")

        changes = [
            {"item_type_id": it1.pk, "service_id": svc.pk, "new_price": "800"},
            {"item_type_id": it2.pk, "service_id": svc.pk, "new_price": "1200"},
        ]
        self.client.force_login(self.owner)
        resp = self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": ""},
        )
        self.assertRedirects(resp, reverse("dashboard:service_list"))
        self.assertEqual(Price.objects.filter(item_type=it1, service=svc).count(), 1)
        self.assertEqual(Price.objects.filter(item_type=it2, service=svc).count(), 1)
        self.assertTrue(PriceChange.objects.filter(price__item_type=it1).exists())

    # 4. Bulk save updates an existing price
    def test_bulk_save_updates_existing_price(self):
        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "650"},
        ]
        self.client.force_login(self.owner)
        resp = self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": "Annual review"},
        )
        self.assertRedirects(resp, reverse("dashboard:service_list"))
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("650.00"))

    # 5. Bulk save requires a reason when updating an existing price
    def test_bulk_save_requires_reason_for_update(self):
        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "700"},
        ]
        self.client.force_login(self.owner)
        resp = self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": ""},
        )
        # Should redirect back to service_list with an error message
        self.assertRedirects(resp, reverse("dashboard:service_list"))
        # Price should not have changed
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("500.00"))

    # 6. Staff cannot bulk save
    def test_staff_cannot_bulk_save(self):
        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "600"},
        ]
        self.client.force_login(self.staff)
        resp = self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": "test"},
        )
        self.assertEqual(resp.status_code, 403)
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("500.00"))

    # 7. Invalid (negative) price rejected
    def test_invalid_price_rejected(self):
        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "-10"},
        ]
        self.client.force_login(self.owner)
        resp = self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": "test"},
        )
        self.assertRedirects(resp, reverse("dashboard:service_list"))
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("500.00"))

    # 8. Unusually large price (> 500 000) rejected
    def test_large_price_warning(self):
        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "1000000"},
        ]
        self.client.force_login(self.owner)
        resp = self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": "test"},
        )
        self.assertRedirects(resp, reverse("dashboard:service_list"))
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("500.00"))

    # 9. Existing order unaffected after bulk save
    def test_existing_order_unaffected_after_bulk_save(self):
        from apps.orders.models import Order

        order = make_order(self.staff, items=[(self.price, 2)])
        order_item = order.items.first()
        original_unit_price = order_item.unit_price

        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "900"},
        ]
        self.client.force_login(self.owner)
        self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": "Price rise"},
        )

        order_item.refresh_from_db()
        self.assertEqual(order_item.unit_price, original_unit_price)
        total = Order.objects.with_total().get(pk=order.pk).total
        self.assertEqual(total, original_unit_price * 2)

    # 10. History endpoint returns 200 with changed_by name
    def test_history_endpoint(self):
        from apps.catalog.services import set_price, create_item_type, create_service

        # Create a price via the service so a PriceChange record is created.
        it = create_item_type(self.owner, name="Jacket")
        svc = create_service(self.owner, name="Dry Clean Only")
        price = set_price(self.owner, item_type=it, service=svc, price="1200")

        self.client.force_login(self.owner)
        resp = self.client.get(
            reverse("dashboard:price_history", args=[price.pk])
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(self.owner.full_name.encode(), resp.content)

    # 11. Public prices page reflects updated price
    def test_public_prices_page_reflects_update(self):
        from apps.website.models import SiteProfile

        # Enable public prices
        SiteProfile.objects.update_or_create(pk=1, defaults={"show_prices": True})

        changes = [
            {"item_type_id": self.price.item_type_id, "service_id": self.price.service_id, "new_price": "750"},
        ]
        self.client.force_login(self.owner)
        self.client.post(
            reverse("dashboard:price_bulk_save"),
            {"changes": json.dumps(changes), "reason": "Public test"},
        )
        self.client.logout()

        # The service slug for "Ironing Only" is "ironing-only"
        from django.utils.text import slugify
        slug = slugify(self.price.service.name)
        resp = self.client.get(reverse("service_detail", args=[slug]))
        # Either the page shows the price or redirects there
        if resp.status_code == 302:
            resp = self.client.get(resp["Location"])
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"750", resp.content)
