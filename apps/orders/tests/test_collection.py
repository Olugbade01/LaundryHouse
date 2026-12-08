from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.core.append_only import AppendOnlyError
from apps.core.testing.factories import make_order, make_owner, make_service, make_staff, make_user
from apps.finance.services import record_payment
from apps.orders import services
from apps.orders.models import Collection, CollectionApproval, Order, OrderItem

S = Order.Status


class CollectionTestCase(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        # 12 shirts (₦500) + 2 gowns (₦2,500) = ₦11,000
        self.order = make_order(self.staff, items=[(make_service("Shirt", "500"), 12),
                                                    (make_service("Gown", "2500"), 2)])
        self.shirts, self.gowns = self.order.items.all()

    def pay_all(self):
        record_payment(self.staff, self.order, amount=self.order.get_total(), method="cash")

    def collect(self, quantities, user=None):
        return services.collect_items(user or self.staff, self.order, quantities=quantities,
                                      collected_by_name="Ada Obi")

    def counts(self):
        o = Order.objects.with_item_counts().get(pk=self.order.pk)
        return o.items_in, o.items_collected, o.items_undelivered


class PartialCollectionTests(CollectionTestCase):
    def test_eight_of_twelve_leaves_four_undelivered(self):
        self.pay_all()
        self.collect({self.shirts.pk: 8})
        shirts = OrderItem.objects.with_collected().get(pk=self.shirts.pk)
        self.assertEqual((shirts.collected, shirts.remaining), (8, 4))
        self.assertEqual(self.counts(), (14, 8, 6))
        self.order.refresh_from_db()
        self.assertNotEqual(self.order.status, S.COLLECTED)

    def test_last_hand_over_sets_collected_automatically(self):
        services.change_status(self.staff, self.order, S.PROCESSING)
        services.change_status(self.staff, self.order, S.READY)
        self.pay_all()
        self.collect({self.shirts.pk: 8})
        self.collect({self.shirts.pk: 4, self.gowns.pk: 2})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, S.COLLECTED)
        self.assertEqual(self.counts(), (14, 14, 0))
        last = self.order.status_history.last()
        self.assertEqual((last.from_status, last.to_status, last.changed_by), (S.READY, S.COLLECTED, self.staff))
        self.assertIn("Automatic", last.note)
        self.assertTrue(AuditLog.objects.filter(action="order.status", details__automatic=True).exists())
        self.assertEqual(AuditLog.objects.filter(action="order.collect").count(), 2)

    def test_cannot_collect_more_than_is_left(self):
        self.pay_all()
        self.collect({self.shirts.pk: 10})
        with self.assertRaisesMessage(ValidationError, "at most 2"):
            self.collect({self.shirts.pk: 3})
        self.assertEqual(self.counts()[1], 10)

    def test_invalid_hand_overs(self):
        self.pay_all()
        other = make_order(self.staff, customer_phone="08099999999").items.first()
        for label, quantities in {"nothing": {}, "all zero": {self.shirts.pk: 0},
                                  "negative": {self.shirts.pk: -1}, "other order's item": {other.pk: 1}}.items():
            with self.subTest(label), self.assertRaises(ValidationError):
                self.collect(quantities)
        with self.assertRaises(ValidationError):
            services.collect_items(self.staff, self.order, quantities={self.shirts.pk: 1}, collected_by_name=" ")
        self.assertFalse(Collection.objects.exists())

    def test_customers_cannot_record_hand_overs(self):
        self.pay_all()
        with self.assertRaises(PermissionDenied):
            self.collect({self.shirts.pk: 1}, user=make_user())

    def test_no_collection_on_closed_orders(self):
        services.cancel_order(self.owner, self.order, "Duplicate")
        with self.assertRaises(ValidationError):
            self.collect({self.shirts.pk: 1})

    def test_hand_overs_are_permanent(self):
        self.pay_all()
        collection = self.collect({self.shirts.pk: 1})
        for obj in (collection, collection.lines.get()):
            with self.subTest(obj=obj), self.assertRaises(AppendOnlyError):
                obj.delete()


class BalanceRuleTests(CollectionTestCase):
    def test_refused_while_money_is_owed(self):
        record_payment(self.staff, self.order, amount="10999.99", method="cash")
        with self.assertRaisesMessage(ValidationError, "₦0.01 is still owed"):
            self.collect({self.shirts.pk: 1})

    def test_owner_approval_allows_one_hand_over(self):
        approval = services.approve_collection(self.owner, self.order, "Regular customer, pays Friday")
        self.assertEqual(approval.balance_at_approval, Decimal("11000.00"))
        first = self.collect({self.shirts.pk: 6})
        self.assertEqual(first.approval, approval)
        with self.assertRaisesMessage(ValidationError, "still owed"):
            self.collect({self.shirts.pk: 6})  # the approval is used up
        self.assertTrue(AuditLog.objects.filter(action="order.collection_approved").exists())

    def test_only_owner_approves_and_needs_reason_and_balance(self):
        with self.assertRaises(PermissionDenied):
            services.approve_collection(self.staff, self.order, "please")
        with self.assertRaises(ValidationError):
            services.approve_collection(self.owner, self.order, " ")
        self.pay_all()
        with self.assertRaisesMessage(ValidationError, "no approval is needed"):
            services.approve_collection(self.owner, self.order, "fine")

    def test_approval_lapses_if_balance_goes_up(self):
        services.approve_collection(self.owner, self.order, "Pays later")
        services.add_item(self.staff, self.order, service_id=make_service("Duvet", "4000").pk, quantity=1)
        with self.assertRaises(ValidationError):
            self.collect({self.shirts.pk: 1})
        self.assertIsNone(services.usable_approval(self.order))


class ItemAndCancelRulesAfterCollectionTests(CollectionTestCase):
    def setUp(self):
        super().setUp()
        services.approve_collection(self.owner, self.order, "Pays later")
        self.collect({self.shirts.pk: 8})

    def test_quantity_cannot_go_below_what_was_handed_over(self):
        with self.assertRaisesMessage(ValidationError, "can't be less than 8"):
            services.update_item(self.staff, self.shirts, quantity=7, description="")
        services.update_item(self.staff, self.shirts, quantity=8, description="")

    def test_collected_item_cannot_be_removed(self):
        with self.assertRaisesMessage(ValidationError, "already handed over"):
            services.remove_item(self.staff, self.shirts)

    def test_order_with_hand_overs_cannot_be_cancelled(self):
        with self.assertRaisesMessage(ValidationError, "already handed over"):
            services.cancel_order(self.owner, self.order, "changed mind")


class CollectionViewTests(CollectionTestCase):
    def test_staff_hand_over_through_the_page(self):
        self.pay_all()
        self.client.force_login(self.staff)
        url = reverse("dashboard:collect", args=[self.order.order_number])
        self.assertContains(self.client.get(url), "12 of 12 still here")
        response = self.client.post(url, {f"qty_{self.shirts.pk}": "8", f"qty_{self.gowns.pk}": "0",
                                          "collected_by_name": "Ada's brother"})
        self.assertRedirects(response, reverse("dashboard:order_detail", args=[self.order.order_number]))
        self.assertContains(self.client.get(response.url), "6 not yet collected")  # 4 shirts + 2 gowns

    def test_page_explains_balance_and_approval_is_owner_only(self):
        self.client.force_login(self.staff)
        url = reverse("dashboard:collect", args=[self.order.order_number])
        self.assertContains(self.client.get(url), "is still owed")
        approve_url = reverse("dashboard:collection_approve", args=[self.order.order_number])
        self.assertEqual(self.client.get(approve_url).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(approve_url, {"reason": "Known customer"})
        self.assertTrue(CollectionApproval.objects.filter(order=self.order).exists())
