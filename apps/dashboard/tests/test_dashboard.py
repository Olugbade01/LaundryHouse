"""Phase 5 staff screens: overview, balances, items still in the shop, search, guest-link queue."""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts import linking
from apps.accounts.models import GuestLinkRequest
from apps.core.testing.factories import make_order, make_owner, make_service, make_staff, make_user
from apps.dashboard import queries
from apps.finance.services import record_payment
from apps.orders.models import Order
from apps.orders.services import cancel_order, collect_items


class Setup(TestCase):
    """
    Shirt ₦500. Orders:
      a  guest 0803..., 2 shirts = ₦1,000, paid ₦400        -> owes ₦600, 2 items here
      b  same guest phone, 1 shirt = ₦500, nothing paid     -> owes ₦500, 1 item here
      c  account holder, 4 shirts = ₦2,000, paid in full, all collected -> owes nothing
      d  guest, 3 shirts, cancelled                         -> not counted anywhere
    """

    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.shirt = make_service("Shirt", "500")
        self.account = make_user("bola@example.com", name="Bola Ade")
        self.a = make_order(self.staff, items=[(self.shirt, 2)], customer_name="Ada Obi")
        record_payment(self.staff, self.a, amount=Decimal("400"), method="cash")
        self.b = make_order(self.staff, items=[(self.shirt, 1)], customer_name="Ada O.")
        self.c = make_order(self.staff, items=[(self.shirt, 4)], customer_name="Bola Ade",
                            customer_phone="08055555555", account=self.account)
        record_payment(self.staff, self.c, amount=Decimal("2000"), method="pos")
        item = self.c.items.get()
        collect_items(self.staff, self.c, quantities={item.pk: 4}, collected_by_name="Bola")
        self.d = make_order(self.staff, items=[(self.shirt, 3)], customer_name="Cancel Me",
                            customer_phone="08077777777")
        cancel_order(self.owner, self.d, "Duplicate")


class BalanceTests(Setup):
    def test_owing_orders_and_total(self):
        owing = list(queries.owing_orders())
        self.assertEqual(owing, [self.a, self.b])
        self.assertEqual([o.balance for o in owing], [Decimal("600.00"), Decimal("500.00")])
        stats = queries.overview()
        self.assertEqual(stats["owed"], Decimal("1100.00"))
        self.assertEqual(stats["owing_count"], 2)

    def test_guests_with_the_same_phone_are_one_customer(self):
        groups = queries.balances_by_customer(queries.owing_orders())
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["owed"], Decimal("1100.00"))
        self.assertEqual(groups[0]["orders"], [self.a, self.b])

    def test_account_holders_are_grouped_by_account(self):
        other_phone = make_order(self.staff, items=[(self.shirt, 1)], customer_phone="08066666666",
                                 account=self.account)
        groups = queries.balances_by_customer(queries.owing_orders())
        bola = next(g for g in groups if not g["is_guest"])
        self.assertEqual((bola["name"], bola["owed"], bola["orders"]), ("Bola Ade", Decimal("500.00"), [other_phone]))

    def test_order_collected_with_owner_approval_still_shows_as_owing(self):
        from apps.orders.services import approve_collection

        approve_collection(self.owner, self.b, "Regular customer, pays Friday")
        collect_items(self.staff, self.b, quantities={self.b.items.get().pk: 1}, collected_by_name="Ada")
        self.assertIn(self.b, list(queries.owing_orders()))

    def test_balances_page(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("dashboard:balances"))
        self.assertContains(response, "₦1,100.00")
        self.assertContains(response, self.a.order_number)
        self.assertNotContains(response, self.c.order_number)
        self.assertNotContains(response, self.d.order_number)


class UndeliveredTests(Setup):
    def test_counts_items_still_in_the_shop(self):
        self.assertEqual(list(queries.undelivered_orders()), [self.a, self.b])
        stats = queries.overview()
        self.assertEqual((stats["undelivered_items"], stats["undelivered_count"]), (3, 2))

    def test_partly_collected_order_shows_what_is_left(self):
        from apps.orders.services import approve_collection

        # Money is still owed, so the owner approves this hand-over first.

        approve_collection(self.owner, self.a, "Takes one now")
        collect_items(self.staff, self.a, quantities={self.a.items.get().pk: 1}, collected_by_name="Ada")
        order = queries.undelivered_orders().get(pk=self.a.pk)
        self.assertEqual((order.items_undelivered, order.items_in), (1, 2))

    def test_page(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("dashboard:undelivered"))
        self.assertContains(response, "3 items from 2 orders")


class OverviewTests(Setup):
    def test_status_counts_and_page(self):
        stats = queries.overview()
        # c is fully handed over and paid, but stays open until the owner closes it.
        self.assertEqual((stats["received"], stats["processing"], stats["ready"]), (3, 0, 0))
        self.assertEqual(list(queries.ready_to_close()), [self.c])
        self.client.force_login(self.staff)
        response = self.client.get(reverse("dashboard:home"))
        self.assertContains(response, "₦1,100.00")
        self.assertContains(response, self.a.order_number)


class SearchTests(Setup):
    def found(self, **params):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("dashboard:order_list"), params)
        self.assertEqual(response.status_code, 200)
        return set(response.context["page"].object_list)

    def test_by_name(self):
        self.assertEqual(self.found(q="bola"), {self.c})

    def test_by_phone_typed_any_way(self):
        for typed in ["0803 123 4567", "+2348031234567", "08031234567", "1234567"]:
            with self.subTest(typed=typed):
                self.assertEqual(self.found(q=typed), {self.a, self.b})

    def test_by_order_number_or_part_of_it(self):
        self.assertEqual(self.found(q=self.c.order_number), {self.c})
        self.assertEqual(self.found(q=self.c.order_number.lower()), {self.c})

    def test_by_account_email(self):
        self.assertEqual(self.found(q="bola@example"), {self.c})

    def test_by_date(self):
        Order.objects.filter(pk=self.a.pk).update(created_at=timezone.now() - timedelta(days=10))
        today = timezone.localdate()
        self.assertEqual(self.found(date_from=today.isoformat()), {self.b, self.c, self.d})
        self.assertEqual(self.found(date_to=(today - timedelta(days=5)).isoformat()), {self.a})

    def test_owing_and_undelivered_filters_skip_cancelled_orders(self):
        self.assertEqual(self.found(owing="on"), {self.a, self.b})
        self.assertEqual(self.found(undelivered="on"), {self.a, self.b})

    def test_status_filter_and_combined(self):
        self.assertEqual(self.found(status="cancelled"), {self.d})
        self.assertEqual(self.found(q="Ada", owing="on"), {self.a, self.b})

    def test_bad_dates_are_ignored_safely(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("dashboard:order_list"), {"date_from": "2026-12-10", "date_to": "2026-12-01"})
        self.assertContains(response, "before the")


class LinkQueueTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.customer = make_user("ada@example.com")
        self.customer.phone = "+2348031234567"
        self.customer.save(update_fields=["phone"])
        self.order = make_order(self.staff)
        self.link = linking.confirm_link(self.customer, self.order)
        self.url = reverse("dashboard:link_decide", args=[self.link.pk])

    def test_queue_shows_waiting_requests(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("dashboard:link_queue"))
        self.assertContains(response, self.order.order_number)
        self.assertEqual(queries.overview()["links_waiting"], 1)

    def test_staff_approve_through_the_page(self):
        self.client.force_login(self.staff)
        response = self.client.post(self.url, {"decision": "approve", "note": "Checked ID"})
        self.assertRedirects(response, reverse("dashboard:link_queue"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.customer, self.customer)

    def test_reject_needs_a_note(self):
        self.client.force_login(self.staff)
        response = self.client.post(self.url, {"decision": "reject", "note": ""})
        self.assertEqual(response.status_code, 200)
        self.link.refresh_from_db()
        self.assertEqual(self.link.status, GuestLinkRequest.Status.AWAITING_STAFF)

    def test_deciding_twice_shows_an_error(self):
        self.client.force_login(self.staff)
        self.client.post(self.url, {"decision": "reject", "note": "Not theirs"})
        response = self.client.post(self.url, {"decision": "approve"})
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertIsNone(self.order.customer)

    def test_customers_cannot_see_or_use_the_queue(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("dashboard:link_queue")).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"decision": "approve"}).status_code, 403)
        self.order.refresh_from_db()
        self.assertIsNone(self.order.customer)


class NewPagesAccessTests(TestCase):
    def test_customers_and_visitors_are_kept_out(self):
        urls = [reverse(n) for n in ["dashboard:home", "dashboard:balances", "dashboard:undelivered",
                                     "dashboard:link_queue"]]
        for url in urls:
            with self.subTest(url=url, who="visitor"):
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        self.client.force_login(make_user())
        for url in urls:
            with self.subTest(url=url, who="customer"):
                self.assertEqual(self.client.get(url).status_code, 403)
