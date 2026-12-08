"""Customer portal: customers only ever see their own records. Plus guest tracking and adding orders."""

from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import GuestLinkRequest
from apps.audit.models import AuditLog
from apps.core.testing.factories import make_order, make_staff, make_user
from apps.finance.services import record_payment
from apps.orders.models import Order


class IsolationTests(TestCase):
    """Ada and Bola each have an order with a receipt. Neither may see the other's."""

    def setUp(self):
        staff = make_staff()
        self.ada = make_user("ada@example.com")
        self.bola = make_user("bola@example.com")
        self.ada_order = make_order(staff, account=self.ada, customer_name="Ada Obi")
        self.bola_order = make_order(staff, account=self.bola, customer_name="Bola Ade",
                                     customer_phone="08055555555")
        self.guest_order = make_order(staff, customer_name="Guest Person", customer_phone="08077777777")
        self.ada_receipt = record_payment(staff, self.ada_order, amount=Decimal("100"), method="cash")
        self.bola_receipt = record_payment(staff, self.bola_order, amount=Decimal("100"), method="cash")
        self.client.force_login(self.ada)

    def test_for_customer_returns_only_own_orders(self):
        self.assertEqual(list(Order.objects.for_customer(self.ada)), [self.ada_order])

    def test_order_list_shows_only_own_orders(self):
        response = self.client.get(reverse("portal:orders"))
        self.assertContains(response, self.ada_order.order_number)
        self.assertNotContains(response, self.bola_order.order_number)
        self.assertNotContains(response, self.guest_order.order_number)

    def test_other_peoples_orders_are_404(self):
        self.assertEqual(self.client.get(reverse("portal:order_detail", args=[self.ada_order.order_number])).status_code, 200)
        for order in [self.bola_order, self.guest_order]:
            with self.subTest(order=order.order_number):
                response = self.client.get(reverse("portal:order_detail", args=[order.order_number]))
                self.assertEqual(response.status_code, 404)

    def test_other_peoples_receipts_are_404(self):
        mine = reverse("portal:receipt", args=[self.ada_receipt.receipt_number])
        self.assertContains(self.client.get(mine), self.ada_receipt.receipt_number)
        theirs = reverse("portal:receipt", args=[self.bola_receipt.receipt_number])
        self.assertEqual(self.client.get(theirs).status_code, 404)

    def test_visitors_must_log_in(self):
        self.client.logout()
        url = reverse("portal:order_detail", args=[self.ada_order.order_number])
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_customers_cannot_open_staff_receipts_or_orders(self):
        self.assertEqual(self.client.get(reverse("dashboard:receipt", args=[self.ada_receipt.receipt_number])).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:order_detail", args=[self.ada_order.order_number])).status_code, 403)

    def test_order_page_shows_money_and_receipt_but_no_staff_notes(self):
        Order.objects.filter(pk=self.ada_order.pk).update(notes="INTERNAL: difficult customer")
        response = self.client.get(reverse("portal:order_detail", args=[self.ada_order.order_number]))
        self.assertContains(response, self.ada_receipt.receipt_number)
        self.assertContains(response, "₦900.00")  # 2 shirts at ₦500, ₦100 paid
        self.assertNotContains(response, "INTERNAL")


class StartTests(TestCase):
    def test_staff_go_to_the_dashboard_and_customers_to_their_orders(self):
        self.client.force_login(make_staff())
        self.assertRedirects(self.client.get(reverse("portal:start")), reverse("dashboard:home"))
        self.client.force_login(make_user())
        self.assertRedirects(self.client.get(reverse("portal:start")), reverse("portal:orders"))


class TrackTests(TestCase):
    def setUp(self):
        self.order = make_order(make_staff(), customer_name="Ada Obi")
        self.url = reverse("portal:track")

    def track(self, number=None, phone="0803 123 4567"):
        return self.client.post(self.url, {"order_number": number or self.order.order_number, "phone": phone})

    def test_right_number_and_phone_shows_the_order(self):
        response = self.track()
        self.assertContains(response, self.order.order_number)
        self.assertContains(response, "Received")

    def test_number_can_be_typed_short(self):
        short = str(int(self.order.order_number.split("-")[1]))  # "ALH-000001" -> "1"
        self.assertContains(self.track(number=short), self.order.order_number)

    def test_wrong_phone_shows_nothing(self):
        response = self.track(phone="08011111111")
        self.assertContains(response, "couldn&#x27;t find an order")
        self.assertNotContains(response, "Ada Obi")

    def test_shows_that_one_order_only(self):
        other = make_order(make_staff("s2@example.com"))  # same phone, different order
        response = self.track()
        self.assertNotContains(response, other.order_number)

    def test_rate_limited_per_order(self):
        for _ in range(10):
            self.track(phone="08011111111")
        self.assertEqual(self.track().status_code, 429)


class AddOrdersTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.ada = make_user("ada@example.com")
        self.client.force_login(self.ada)

    def test_email_match_is_listed_and_added_on_confirmation(self):
        order = make_order(self.staff, customer_phone="08099999999", customer_email="ada@example.com")
        response = self.client.get(reverse("portal:orders"))
        self.assertContains(response, "We found 1 earlier order")
        self.assertNotContains(response, order.order_number)  # not shown until confirmed
        self.client.post(reverse("portal:confirm_found", args=[order.order_number]))
        order.refresh_from_db()
        self.assertEqual(order.customer, self.ada)

    def test_cannot_confirm_an_order_that_was_not_found_for_you(self):
        order = make_order(self.staff, customer_email="someone@example.com")
        response = self.client.post(reverse("portal:confirm_found", args=[order.order_number]))
        self.assertEqual(response.status_code, 404)
        order.refresh_from_db()
        self.assertIsNone(order.customer)

    def test_phone_only_orders_are_not_listed_but_can_be_claimed_by_ticket_number(self):
        self.client.post(reverse("portal:my_details"), {"full_name": "Ada Obi", "phone": "0803 123 4567"})
        order = make_order(self.staff)  # phone 0803 123 4567, no email
        page = self.client.get(reverse("portal:link_orders"))
        self.assertNotContains(page, order.order_number)
        self.client.post(reverse("portal:link_orders"), {"order_number": order.order_number})
        link = GuestLinkRequest.objects.get()
        self.assertEqual(link.status, GuestLinkRequest.Status.AWAITING_STAFF)
        order.refresh_from_db()
        self.assertIsNone(order.customer)  # waits for staff

    def test_claiming_someone_elses_order_gives_the_general_message(self):
        order = make_order(self.staff, customer_phone="08011111111")
        response = self.client.post(reverse("portal:link_orders"), {"order_number": order.order_number})
        self.assertContains(response, "couldn&#x27;t match that order")
        self.assertFalse(GuestLinkRequest.objects.exists())

    def test_phone_change_is_audit_logged(self):
        self.client.post(reverse("portal:my_details"), {"full_name": "Ada Obi", "phone": "0803 123 4567"})
        self.ada.refresh_from_db()
        self.assertEqual(self.ada.phone, "+2348031234567")
        self.assertTrue(AuditLog.objects.filter(action="account.details_changed", actor=self.ada).exists())
