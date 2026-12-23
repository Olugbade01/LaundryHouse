"""Closing an order: owner only, only when everything is handed over and paid; then nothing can change."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.core.testing.factories import make_order, make_owner, make_price, make_staff
from apps.finance.services import issue_refund, record_payment, reverse_transaction
from apps.orders import services
from apps.orders.models import Order

S = Order.Status


class CloseTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.order = make_order(self.staff, items=[(make_price("Shirt", "500"), 2)])  # ₦1,000
        self.item = self.order.items.get()

    def pay_and_collect(self):
        self.receipt = record_payment(self.staff, self.order, amount=Decimal("1000"), method="cash")
        services.collect_items(self.staff, self.order, quantities={self.item.pk: 2}, collected_by_name="Ada")

    def test_cannot_close_with_items_left_or_money_owed(self):
        problems = " ".join(services.close_problems(self.order))
        self.assertIn("2 items not yet handed over", problems)
        self.assertIn("₦1,000.00 is still owed", problems)
        with self.assertRaises(ValidationError):
            services.close_order(self.owner, self.order)

    def test_owner_closes_and_it_is_recorded(self):
        self.pay_and_collect()
        services.close_order(self.owner, self.order, note="All good")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.COLLECTED)
        last = self.order.status_history.last()
        self.assertEqual((last.to_status, last.changed_by, last.note), (S.COLLECTED, self.owner, "All good"))
        self.assertTrue(AuditLog.objects.filter(action="order.close", actor=self.owner).exists())

    def test_staff_cannot_close(self):
        self.pay_and_collect()
        with self.assertRaises(PermissionDenied):
            services.close_order(self.staff, self.order)

    def test_nothing_can_change_after_closing(self):
        self.pay_and_collect()
        services.close_order(self.owner, self.order)
        attempts = {
            "payment": lambda: record_payment(self.staff, self.order, amount=Decimal("1"), method="cash"),
            "refund": lambda: issue_refund(self.owner, self.order, amount=Decimal("1"), method="cash", reason="x"),
            "reversal": lambda: reverse_transaction(self.owner, self.receipt.transaction, reason="x"),
            "status": lambda: services.change_status(self.owner, self.order, S.PROCESSING, expected_status=S.COLLECTED),
            "add item": lambda: services.add_item(self.owner, self.order, price_id=self.item.service_id, quantity=1),
            "edit item": lambda: services.update_item(self.owner, self.item, quantity=3, description=""),
            "cancel": lambda: services.cancel_order(self.owner, self.order, "x"),
            "close again": lambda: services.close_order(self.owner, self.order),
        }
        for name, attempt in attempts.items():
            with self.subTest(name):
                with self.assertRaises(ValidationError):
                    attempt()
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.get_total()), (S.COLLECTED, Decimal("1000.00")))

    def test_close_button_through_the_page(self):
        self.pay_and_collect()
        url = reverse("dashboard:order_close", args=[self.order.order_number])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(url, {"note": ""})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.COLLECTED)
