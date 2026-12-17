from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import Price
from apps.core.testing.factories import make_order, make_owner, make_price, make_staff, make_user
from apps.orders.models import Order


class AccessTests(TestCase):
    def setUp(self):
        self.order = make_order(make_staff())
        self.urls = [reverse("dashboard:home"), reverse("dashboard:order_list"),
                     reverse("dashboard:order_new"),
                     reverse("dashboard:order_detail", args=[self.order.order_number]),
                     reverse("dashboard:order_ticket", args=[self.order.order_number]),
                     reverse("dashboard:service_list"), reverse("dashboard:balances"),
                     reverse("dashboard:undelivered"), reverse("dashboard:link_queue")]

    def test_anonymous_visitors_are_sent_to_login(self):
        for url in self.urls:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_customers_are_refused(self):
        self.client.force_login(make_user())
        for url in self.urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_staff_can_open_pages_but_not_owner_pages(self):
        self.client.force_login(make_user("s2@example.com", group="Staff"))
        for url in self.urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboard:website_edit")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:collection_approve",
                                                args=[self.order.order_number])).status_code, 403)


class NewOrderViewTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.client.force_login(self.staff)
        self.shirt = make_price("Shirt", "500")

    def post_order(self, **extra):
        data = {"customer_name": "Ada Obi", "customer_phone": "0803 123 4567",
                "items-TOTAL_FORMS": "2", "items-INITIAL_FORMS": "0",
                "items-0-price": self.shirt.pk, "items-0-quantity": "3",
                **extra}
        return self.client.post(reverse("dashboard:order_new"), data)

    def test_creates_order_with_catalog_price(self):
        response = self.post_order()
        order = Order.objects.get()
        self.assertRedirects(response, reverse("dashboard:order_detail", args=[order.order_number]))
        self.assertEqual(order.items.get().unit_price, Decimal("500.00"))
        self.assertEqual(Order.objects.with_total().get(pk=order.pk).total, Decimal("1500.00"))

    def test_links_to_account_by_email(self):
        customer = make_user("ada@example.com")
        self.post_order(account_email="ADA@example.com")
        self.assertEqual(Order.objects.get().customer, customer)

    def test_unknown_account_email_is_an_error(self):
        response = self.post_order(account_email="nobody@example.com")
        self.assertContains(response, "No active account has this email.")
        self.assertFalse(Order.objects.exists())

    def test_ticket_shows_business_name_and_order_number(self):
        self.post_order()
        order = Order.objects.get()
        response = self.client.get(reverse("dashboard:order_ticket", args=[order.order_number]))
        self.assertContains(response, "Adewumi LaundryHouse")
        self.assertContains(response, "ALH-000001")
        self.assertContains(response, "₦1,500.00")
        self.assertContains(response, "0803 123 4567")


class OwnerViewTests(TestCase):
    def setUp(self):
        self.owner = make_owner()
        self.client.force_login(self.owner)

    def test_owner_adds_pair_and_changes_its_price(self):
        # The whole owner-facing price-list surface renders, including the edit pages.
        for url in [reverse("dashboard:service_list")]:
            self.assertEqual(self.client.get(url).status_code, 200)
        # The price list is item type + service + a price for the pair.
        self.client.post(reverse("dashboard:item_type_add"), {"item_type-name": "Duvet"})
        self.client.post(reverse("dashboard:service_add"), {"service-name": "Bedding"})
        from apps.catalog.models import ItemType, Service
        item_type = ItemType.objects.get(name="Duvet")
        service = Service.objects.get(name="Bedding")
        for url in [reverse("dashboard:item_type_edit", args=[item_type.pk]),
                    reverse("dashboard:service_edit", args=[service.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(reverse("dashboard:price_add"),
                         {"item_type": item_type.pk, "service": service.pk, "price": "3000"})
        price = Price.objects.get(item_type=item_type, service=service)
        self.assertEqual(price.current_price, Decimal("3000.00"))
        self.assertEqual(self.client.get(reverse("dashboard:price_edit", args=[price.pk])).status_code, 200)
        self.client.post(reverse("dashboard:price_edit", args=[price.pk]),
                         {"new_price": "3500", "reason": "Costs went up"})
        price.refresh_from_db()
        self.assertEqual(price.current_price, Decimal("3500.00"))
        self.assertEqual(price.price_changes.count(), 2)

    def test_owner_cancels_order(self):
        order = make_order(make_staff())
        self.client.post(reverse("dashboard:order_cancel", args=[order.order_number]), {"reason": "Duplicate"})
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)


class MoneyViewTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.order = make_order(self.staff, items=[(make_price("Shirt", "500"), 4)])  # ₦2,000
        self.detail = reverse("dashboard:order_detail", args=[self.order.order_number])

    def test_staff_records_payment_and_sees_receipt(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("dashboard:payment_add", args=[self.order.order_number]),
                                    {"amount": "1500", "method": "pos", "reference": "POS-778"}, follow=True)
        self.assertContains(response, "ALH-R-000001")
        self.assertContains(response, "Adewumi LaundryHouse")
        self.assertContains(response, "₦1,500.00")
        self.assertContains(response, "Payment receipt")
        self.assertContains(self.client.get(self.detail), "₦500.00")  # balance

    def test_overpayment_shows_an_error(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse("dashboard:payment_add", args=[self.order.order_number]),
                                    {"amount": "2500", "method": "cash"}, follow=True)
        self.assertContains(response, "Overpayment isn")
        self.assertFalse(self.order.transactions.exists())

    def test_refund_slip_is_labelled_refund_and_owner_only(self):
        from apps.finance.services import record_payment
        record_payment(self.staff, self.order, amount="2000", method="cash")
        refund_url = reverse("dashboard:refund_add", args=[self.order.order_number])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(refund_url).status_code, 403)
        self.client.force_login(make_owner())
        response = self.client.post(refund_url, {"amount": "300", "method": "cash", "reason": "Button lost"},
                                    follow=True)
        self.assertContains(response, "REFUND")
        self.assertContains(response, "ALH-R-000002")
        self.assertContains(response, "Button lost")
