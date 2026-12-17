from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.catalog.models import PriceChange
from apps.catalog.services import create_item_type, create_service, set_price
from apps.core.append_only import AppendOnlyError
from apps.core.testing.factories import make_order, make_owner, make_staff
from apps.orders.models import Order


class PriceTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.staff = make_staff()
        self.item_type = create_item_type(self.owner, name="Shirt")
        self.service = create_service(self.owner, name="Ironing Only")
        self.price = set_price(self.owner, item_type=self.item_type, service=self.service, price="500")

    def test_new_pair_records_its_first_price(self):
        first = PriceChange.objects.get(price=self.price)
        self.assertIsNone(first.old_price)
        self.assertEqual(first.new_price, Decimal("500.00"))
        self.assertEqual(first.changed_by, self.owner)

    def test_owner_changes_price_with_history_and_audit(self):
        set_price(self.owner, item_type=self.item_type, service=self.service, price="650",
                  reason="New year prices")
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("650.00"))
        latest = PriceChange.objects.filter(price=self.price).first()
        self.assertEqual((latest.old_price, latest.new_price, latest.changed_by),
                         (Decimal("500.00"), Decimal("650.00"), self.owner))
        self.assertTrue(AuditLog.objects.filter(action="price.change").exists())

    def test_staff_cannot_touch_the_price_list(self):
        with self.assertRaises(PermissionDenied):
            set_price(self.staff, item_type=self.item_type, service=self.service, price="100")
        with self.assertRaises(PermissionDenied):
            create_service(self.staff, name="Wash and fold")
        with self.assertRaises(PermissionDenied):
            create_item_type(self.staff, name="Trouser")
        self.price.refresh_from_db()
        self.assertEqual(self.price.current_price, Decimal("500.00"))

    def test_invalid_price_changes_are_refused(self):
        for price, reason in [("-1", "oops"), ("650", ""), ("500", "same price")]:
            with self.subTest(price=price, reason=reason), self.assertRaises(ValidationError):
                set_price(self.owner, item_type=self.item_type, service=self.service, price=price, reason=reason)

    def test_existing_orders_keep_their_price(self):
        order = make_order(self.staff, items=[(self.price, 2)])
        set_price(self.owner, item_type=self.item_type, service=self.service, price="900", reason="Price rise")
        self.assertEqual(order.items.get().unit_price, Decimal("500.00"))
        self.assertEqual(Order.objects.with_total().get(pk=order.pk).total, Decimal("1000.00"))

    def test_price_history_is_append_only(self):
        with self.assertRaises(AppendOnlyError):
            PriceChange.objects.get().delete()
