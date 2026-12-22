"""Customer portal: customers only ever see their own records. Plus guest tracking and adding orders."""

from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import GuestLinkRequest
from apps.audit.models import AuditLog
from apps.core.testing.factories import make_order, make_price, make_staff, make_user
from apps.finance.services import record_payment
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.orders.services import create_online_order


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


# ---------- Online order placement ----------

class PlaceOrderServiceTests(TestCase):
    """Unit tests for create_online_order: rules, notifications, audit."""

    def setUp(self):
        self.staff = make_staff()
        self.price = make_price()
        self.customer = make_user("cust@example.com", name="Ada Obi")
        self.customer.phone = "+2348031234567"
        self.customer.save(update_fields=["phone"])
        self.items = [{"price_id": self.price.pk, "quantity": 2}]

    def _place(self, **kwargs):
        kwargs.setdefault("delivery_type", "walk_in")
        kwargs.setdefault("items", self.items)
        return create_online_order(self.customer, **kwargs)

    def test_walk_in_order_is_created_with_online_channel(self):
        order = self._place()
        self.assertEqual(order.channel, Order.Channel.ONLINE)
        self.assertEqual(order.customer, self.customer)
        self.assertEqual(order.created_by, self.customer)
        self.assertEqual(order.delivery_address, "")

    def test_pickup_order_stores_address(self):
        order = self._place(delivery_type="pickup", delivery_address="12 Lagos Road, Abuja")
        self.assertEqual(order.delivery_address, "12 Lagos Road, Abuja")
        self.assertEqual(order.pickup_fee, Decimal("0.00"))  # not set yet — staff call

    def test_pickup_order_requires_address(self):
        from django.core.exceptions import ValidationError
        with self.assertRaisesMessage(ValidationError, "Enter your address"):
            self._place(delivery_type="pickup", delivery_address="")

    def test_staff_cannot_place_online_orders(self):
        from django.core.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            create_online_order(self.staff, delivery_type="walk_in", items=self.items)

    def test_customer_notification_is_sent(self):
        order = self._place()
        self.assertTrue(
            Notification.objects.filter(order=order, kind=Notification.Kind.RECEIVED).exists()
        )

    def test_staff_alert_notification_is_created_per_staff_user(self):
        make_staff("staff2@example.com")
        order = self._place()
        alerts = Notification.objects.filter(order=order, kind=Notification.Kind.ONLINE_ORDER)
        # One alert per staff user (2 staff: the setUp one + staff2).
        self.assertEqual(alerts.count(), 2)

    def test_staff_alert_message_mentions_walk_in(self):
        order = self._place(delivery_type="walk_in")
        alert = Notification.objects.filter(order=order, kind=Notification.Kind.ONLINE_ORDER).first()
        self.assertIn("Walk-in", alert.message)

    def test_staff_alert_message_mentions_pickup_and_address(self):
        order = self._place(delivery_type="pickup", delivery_address="5 Test Street")
        alert = Notification.objects.filter(order=order, kind=Notification.Kind.ONLINE_ORDER).first()
        self.assertIn("Pickup", alert.message)
        self.assertIn("5 Test Street", alert.message)

    def test_audit_log_is_written(self):
        order = self._place()
        self.assertTrue(AuditLog.objects.filter(action="order.create_online", object_id=str(order.pk)).exists())

    def test_order_number_is_assigned(self):
        order = self._place()
        self.assertTrue(order.order_number.startswith("ALH-"))

    def test_order_in_customer_queryset(self):
        order = self._place()
        self.assertIn(order, Order.objects.for_customer(self.customer))

    def test_order_not_visible_to_another_customer(self):
        order = self._place()
        other = make_user("other@example.com")
        self.assertNotIn(order, Order.objects.for_customer(other))


class PlaceOrderViewTests(TestCase):
    """HTTP-level tests for the portal place_order view."""

    def setUp(self):
        self.price = make_price()
        self.customer = make_user("cust@example.com", name="Ada Obi")
        self.customer.phone = "+2348031234567"
        self.customer.save(update_fields=["phone"])
        self.client.force_login(self.customer)
        self.url = reverse("portal:place_order")

    def _post(self, delivery_type="walk_in", address="", extra_items=None):
        data = {
            "delivery_type": delivery_type,
            "delivery_address": address,
            "notes": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-item_type": str(self.price.item_type_id),
            "items-0-service": str(self.price.service_id),
            "items-0-quantity": "2",
            "items-0-description": "",
        }
        if extra_items:
            data.update(extra_items)
        return self.client.post(self.url, data, follow=True)

    def test_get_shows_form(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Place an order")

    def test_walk_in_order_redirects_to_detail(self):
        response = self._post()
        order = Order.objects.filter(channel=Order.Channel.ONLINE).first()
        self.assertIsNotNone(order)
        self.assertRedirects(response, reverse("portal:order_detail", args=[order.order_number]))

    def test_success_message_shown(self):
        response = self._post()
        self.assertContains(response, "Order")
        self.assertContains(response, "placed")

    def test_pickup_requires_address(self):
        response = self.client.post(self.url, {
            "delivery_type": "pickup",
            "delivery_address": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-item_type": str(self.price.item_type_id),
            "items-0-service": str(self.price.service_id),
            "items-0-quantity": "2",
            "items-0-description": "",
        })
        self.assertContains(response, "Enter your address")
        self.assertFalse(Order.objects.filter(channel=Order.Channel.ONLINE).exists())

    def test_staff_redirected_to_dashboard_new_order(self):
        self.client.force_login(make_staff())
        self.assertRedirects(self.client.get(self.url), reverse("dashboard:order_new"))

    def test_customer_without_phone_redirected_to_details(self):
        no_phone = make_user("nophone@example.com")
        self.client.force_login(no_phone)
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("portal:my_details"))

    def test_unauthenticated_redirects_to_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertRedirects(response, f"{reverse('login')}?next={self.url}")

    def test_unavailable_pair_gives_error(self):
        """Submitting an item type + service combination that has no price gives a form error."""
        from apps.catalog.models import Service
        # Create a service that exists but has no price paired with the Shirt item type.
        no_price_service, _ = Service.objects.get_or_create(name="Hand Wash Only")
        response = self.client.post(self.url, {
            "delivery_type": "walk_in",
            "delivery_address": "",
            "notes": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-item_type": str(self.price.item_type_id),
            "items-0-service": str(no_price_service.pk),
            "items-0-quantity": "1",
            "items-0-description": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Order.objects.filter(channel=Order.Channel.ONLINE).exists())


class OnlineOrderDashboardTests(TestCase):
    """Staff see the delivery address and pending-fee alert on the order detail."""

    def setUp(self):
        self.staff = make_staff()
        self.price = make_price()
        self.customer = make_user("cust@example.com", name="Ada Obi")
        self.customer.phone = "+2348031234567"
        self.customer.save(update_fields=["phone"])
        self.order = create_online_order(
            self.customer,
            delivery_type="pickup",
            delivery_address="12 Test Street, Lagos",
            items=[{"price_id": self.price.pk, "quantity": 1}],
        )
        self.client.force_login(self.staff)

    def test_order_detail_shows_pickup_address(self):
        response = self.client.get(reverse("dashboard:order_detail", args=[self.order.order_number]))
        self.assertContains(response, "12 Test Street, Lagos")

    def test_order_detail_prompts_staff_to_set_fee(self):
        response = self.client.get(reverse("dashboard:order_detail", args=[self.order.order_number]))
        self.assertContains(response, "pickup fee")

    def test_dashboard_home_shows_pending_fee_section(self):
        response = self.client.get(reverse("dashboard:home"))
        self.assertContains(response, "fee not set")
        self.assertContains(response, self.order.order_number)

    def test_pending_fee_disappears_after_fee_is_set(self):
        from apps.orders.services import set_fees
        set_fees(self.staff, self.order, pickup_fee="2000", delivery_fee="0")
        response = self.client.get(reverse("dashboard:home"))
        # The order may still appear in other sections (e.g. "Received"), but
        # the pending-fee section should be gone.
        self.assertNotContains(response, "fee not set")
