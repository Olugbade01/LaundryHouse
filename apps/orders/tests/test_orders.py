from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.core.append_only import AppendOnlyError
from apps.core.testing.factories import make_order, make_owner, make_price, make_staff, make_user
from apps.orders import services
from apps.orders.models import Order, OrderStatusHistory

S = Order.Status


class CreateOrderTests(TestCase):
    def setUp(self):
        self.staff = make_staff()

    def test_order_numbers_are_sequential(self):
        numbers = [make_order(self.staff).order_number for _ in range(3)]
        self.assertEqual(numbers, ["ALH-000001", "ALH-000002", "ALH-000003"])

    def test_guest_order_stores_name_and_normalised_phone(self):
        order = make_order(self.staff, customer_phone="0803 123 4567")
        self.assertTrue(order.is_guest)
        self.assertEqual(order.customer_phone, "+2348031234567")
        self.assertEqual(order.status, S.RECEIVED)
        self.assertEqual(order.created_by, self.staff)

    def test_order_linked_to_account_still_stores_name_and_phone(self):
        customer = make_user("ada@example.com")
        order = make_order(self.staff, account=customer)
        self.assertEqual(order.customer, customer)
        self.assertEqual((order.customer_name, order.customer_email), ("Ada Obi", "ada@example.com"))

    def test_price_comes_from_catalog_and_total_is_calculated(self):
        shirt, gown = make_price("Shirt", "500"), make_price("Gown", "2500.50")
        order = make_order(self.staff, items=[(shirt, 3), (gown, 2)])
        self.assertEqual(order.get_total(), Decimal("6501.00"))
        self.assertEqual(Order.objects.with_total().get(pk=order.pk).total, Decimal("6501.00"))

    def test_creation_writes_history_and_audit(self):
        order = make_order(self.staff)
        history = order.status_history.get()
        self.assertEqual((history.from_status, history.to_status, history.changed_by), ("", S.RECEIVED, self.staff))
        self.assertTrue(AuditLog.objects.filter(action="order.create", object_id=str(order.pk)).exists())

    def test_rejected_orders(self):
        cases = {
            "bad phone": {"customer_phone": "12345"},
            "no name": {"customer_name": "  "},
            "no items": {"items": []},
            "inactive service": {"items": [(make_price("Old", "100", active=False), 1)]},
        }
        for label, kwargs in cases.items():
            with self.subTest(label), self.assertRaises(ValidationError):
                make_order(self.staff, **kwargs)
        self.assertFalse(Order.objects.exists())

    def test_failed_order_does_not_use_up_a_number(self):
        with self.assertRaises(ValidationError):
            make_order(self.staff, items=[(make_price("Old", "100", active=False), 1)])
        self.assertEqual(make_order(self.staff).order_number, "ALH-000001")

    def test_customers_cannot_create_walk_in_orders(self):
        with self.assertRaises(PermissionDenied):
            make_order(make_user())


class ItemEditTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.shirt = make_price("Shirt", "500")
        self.order = make_order(self.staff, items=[(self.shirt, 2)])
        self.item = self.order.items.get()

    def test_staff_can_add_update_and_remove_items(self):
        trousers = make_price("Trousers", "700")
        services.add_item(self.staff, self.order, price_id=trousers.pk, quantity=1)
        services.update_item(self.staff, self.item, quantity=5, description="white")
        self.assertEqual(self.order.get_total(), Decimal("3200.00"))
        services.remove_item(self.staff, self.item)
        self.assertEqual(self.order.get_total(), Decimal("700.00"))
        actions = set(AuditLog.objects.values_list("action", flat=True))
        self.assertTrue({"order.item_add", "order.item_update", "order.item_remove"} <= actions)

    def test_cannot_remove_the_last_item(self):
        with self.assertRaises(ValidationError):
            services.remove_item(self.staff, self.item)

    def test_quantity_must_be_positive(self):
        with self.assertRaises(ValidationError):
            services.update_item(self.staff, self.item, quantity=0, description="")

    def test_no_item_changes_on_cancelled_orders(self):
        services.cancel_order(make_owner(), self.order, "Customer changed mind")
        with self.assertRaises(ValidationError):
            services.update_item(self.staff, self.item, quantity=3, description="")

    def test_customers_cannot_edit_items(self):
        with self.assertRaises(PermissionDenied):
            services.update_item(make_user(), self.item, quantity=3, description="")


class StatusTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.order = make_order(self.staff)

    def test_normal_flow_is_recorded(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        services.change_status(self.staff, self.order, S.READY, expected_status=S.PROCESSING, note="On rack 3")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.READY)
        steps = list(self.order.status_history.values_list("from_status", "to_status", "changed_by"))
        self.assertEqual(steps, [("", S.RECEIVED, self.staff.pk), (S.RECEIVED, S.PROCESSING, self.staff.pk),
                                 (S.PROCESSING, S.READY, self.staff.pk)])

    def test_can_step_back_one_step(self):
        services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.RECEIVED)
        services.change_status(self.staff, self.order, S.RECEIVED, expected_status=S.PROCESSING)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.RECEIVED)

    def test_invalid_jumps_are_refused(self):
        # Collected is only set by collecting items; cancelled only by cancel_order.
        for target in [S.READY, S.COLLECTED, S.CANCELLED]:
            with self.subTest(target=target), self.assertRaises(ValidationError):
                services.change_status(self.staff, self.order, target, expected_status=S.RECEIVED)

    def test_only_owner_can_cancel_and_needs_a_reason(self):
        with self.assertRaises(PermissionDenied):
            services.cancel_order(self.staff, self.order, "no")
        with self.assertRaises(ValidationError):
            services.cancel_order(self.owner, self.order, " ")
        services.cancel_order(self.owner, self.order, "Customer changed mind")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.CANCELLED)
        last = self.order.status_history.last()
        self.assertEqual((last.to_status, last.changed_by, last.note), (S.CANCELLED, self.owner, "Customer changed mind"))
        with self.assertRaises(ValidationError):
            services.change_status(self.staff, self.order, S.PROCESSING, expected_status=S.CANCELLED)

    def test_status_history_is_append_only(self):
        with self.assertRaises(AppendOnlyError):
            OrderStatusHistory.objects.first().delete()
