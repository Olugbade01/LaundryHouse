from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.catalog.models import PriceChange
from apps.catalog.services import change_price, create_service
from apps.core.append_only import AppendOnlyError
from apps.core.testing.factories import make_order, make_owner, make_staff


class PriceTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.staff = make_staff()
        self.service = create_service(self.owner, name="Shirt", price="500")

    def test_new_service_records_its_first_price(self):
        first = PriceChange.objects.get(service=self.service)
        self.assertIsNone(first.old_price)
        self.assertEqual(first.new_price, Decimal("500.00"))

    def test_owner_changes_price_with_history_and_audit(self):
        change_price(self.owner, self.service, "650", "New year prices")
        self.service.refresh_from_db()
        self.assertEqual(self.service.current_price, Decimal("650.00"))
        latest = PriceChange.objects.filter(service=self.service).first()
        self.assertEqual((latest.old_price, latest.new_price, latest.changed_by),
                         (Decimal("500.00"), Decimal("650.00"), self.owner))
        self.assertTrue(AuditLog.objects.filter(action="service.change_price").exists())

    def test_staff_cannot_set_prices(self):
        with self.assertRaises(PermissionDenied):
            change_price(self.staff, self.service, "100", "cheaper")
        with self.assertRaises(PermissionDenied):
            create_service(self.staff, name="Trousers", price="700")
        self.service.refresh_from_db()
        self.assertEqual(self.service.current_price, Decimal("500.00"))

    def test_invalid_price_changes_are_refused(self):
        for price, reason in [("-1", "oops"), ("650", ""), ("500", "same price")]:
            with self.subTest(price=price, reason=reason), self.assertRaises(ValidationError):
                change_price(self.owner, self.service, price, reason)

    def test_existing_orders_keep_their_price(self):
        order = make_order(self.staff, items=[(self.service, 2)])
        change_price(self.owner, self.service, "900", "Price rise")
        self.assertEqual(order.items.get().unit_price, Decimal("500.00"))
        self.assertEqual(order.get_total(), Decimal("1000.00"))

    def test_price_history_is_append_only(self):
        with self.assertRaises(AppendOnlyError):
            PriceChange.objects.get().delete()
