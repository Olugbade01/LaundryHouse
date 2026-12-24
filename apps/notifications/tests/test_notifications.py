"""Notifications: the five events, who gets them, emails only after the change is saved."""

from decimal import Decimal
from unittest import mock

from django.core import mail
from django.db import transaction
from django.test import TestCase
from django.urls import reverse

from apps.core.testing.factories import make_order, make_owner, make_staff, make_user
from apps.finance.services import issue_refund, record_payment, reverse_transaction
from apps.notifications.models import Notification
from apps.orders.models import Order
from apps.orders.services import cancel_order, change_status

K = Notification.Kind


class EventTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        self.ada = make_user("ada@example.com")

    def order(self, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            return make_order(self.staff, **kwargs)

    def test_order_received_goes_to_the_account_in_app_and_by_email(self):
        order = self.order(account=self.ada)
        note = Notification.objects.get(order=order)
        self.assertEqual((note.kind, note.user, note.email_to), (K.RECEIVED, self.ada, "ada@example.com"))
        self.assertIn("₦1,000.00", note.message)  # 2 shirts at ₦500
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(order.order_number, mail.outbox[0].subject)
        self.assertIn(reverse("portal:order_detail", args=[order.order_number]), mail.outbox[0].body)
        note.refresh_from_db()
        self.assertIsNotNone(note.emailed_at)

    def test_guests_are_never_emailed_even_if_an_email_was_typed(self):
        order = self.order(customer_email="guest@example.com")
        note = Notification.objects.get(order=order)
        self.assertEqual((note.user, note.email_to), (None, ""))
        self.assertEqual(mail.outbox, [])

    def test_guest_without_email_gets_a_record_but_no_email(self):
        order = self.order()
        self.assertTrue(Notification.objects.filter(order=order, email_to="").exists())
        self.assertEqual(mail.outbox, [])

    def test_ready_payment_cancel_and_refund(self):
        order = self.order(account=self.ada)
        with self.captureOnCommitCallbacks(execute=True):
            change_status(self.staff, order, Order.Status.PROCESSING)
            change_status(self.staff, order, Order.Status.READY)
            receipt = record_payment(self.staff, order, amount=Decimal("400"), method="cash")
            slip = issue_refund(self.owner, order, amount=Decimal("400"), method="cash", reason="Damaged shirt")
            cancel_order(self.owner, order, "Customer changed mind")
        kinds = list(Notification.objects.filter(order=order).order_by("id").values_list("kind", flat=True))
        self.assertEqual(kinds, [K.RECEIVED, K.READY, K.PAYMENT, K.REFUND, K.CANCELLED])
        payment = Notification.objects.get(kind=K.PAYMENT)
        self.assertIn(receipt.receipt_number, payment.message)
        self.assertIn("Still to pay: ₦600.00", payment.message)
        self.assertIn(slip.receipt_number, Notification.objects.get(kind=K.REFUND).message)
        # The owner's private reason is not sent to the customer.
        self.assertNotIn("changed mind", Notification.objects.get(kind=K.CANCELLED).message)
        self.assertEqual(len(mail.outbox), 5)

    def test_no_message_for_processing_or_reversal(self):
        order = self.order(account=self.ada)
        receipt = record_payment(self.staff, order, amount=Decimal("100"), method="cash")
        change_status(self.staff, order, Order.Status.PROCESSING)
        reverse_transaction(self.owner, receipt.transaction, reason="Wrong order")
        kinds = set(Notification.objects.values_list("kind", flat=True))
        self.assertEqual(kinds, {K.RECEIVED, K.PAYMENT})

    def test_fully_paid_message(self):
        order = self.order(account=self.ada)
        record_payment(self.staff, order, amount=Decimal("1000"), method="pos")
        self.assertIn("Fully paid", Notification.objects.get(kind=K.PAYMENT).message)

    def test_unverified_account_gets_in_app_only(self):
        unverified = make_user("new@example.com", verified=False)
        self.order(account=unverified)
        self.assertEqual(Notification.objects.get().email_to, "")
        self.assertEqual(mail.outbox, [])


class SafetyTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.ada = make_user("ada@example.com")

    def test_no_email_when_the_change_fails(self):
        order = make_order(self.staff, account=self.ada)
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    record_payment(self.staff, order, amount=Decimal("100"), method="cash")
                    raise RuntimeError("something later in the same request failed")
        self.assertFalse(Notification.objects.filter(kind=K.PAYMENT).exists())
        self.assertEqual(mail.outbox, [])

    def test_email_failure_is_recorded_and_does_not_undo_the_payment(self):
        order = make_order(self.staff, account=self.ada)
        with mock.patch("apps.notifications.services.send_mail", side_effect=OSError("mail server down")):
            with self.assertLogs("apps.notifications.services", "ERROR"), \
                    self.captureOnCommitCallbacks(execute=True):
                receipt = record_payment(self.staff, order, amount=Decimal("100"), method="cash")
        self.assertTrue(receipt.pk)
        note = Notification.objects.get(kind=K.PAYMENT)
        self.assertIsNone(note.emailed_at)
        self.assertIn("mail server down", note.email_error)
        self.assertIn("OSError", note.email_error)


class PortalMessagesTests(TestCase):
    def setUp(self):
        staff = make_staff()
        self.ada = make_user("ada@example.com")
        self.bola = make_user("bola@example.com")
        self.ada_order = make_order(staff, account=self.ada)
        self.bola_order = make_order(staff, account=self.bola, customer_phone="08055555555")
        self.client.force_login(self.ada)

    def test_customers_see_only_their_own_messages(self):
        response = self.client.get(reverse("portal:notifications"))
        self.assertContains(response, self.ada_order.order_number)
        self.assertNotContains(response, self.bola_order.order_number)

    def test_unread_badge_and_mark_all_read(self):
        self.assertEqual(self.client.get(reverse("portal:orders")).context["unread_notifications"], 1)
        self.client.post(reverse("portal:notifications"))
        self.assertEqual(self.client.get(reverse("portal:orders")).context["unread_notifications"], 0)
        # Bola's message is untouched.
        self.assertTrue(Notification.objects.filter(user=self.bola, read_at__isnull=True).exists())

    def test_staff_see_what_was_sent_on_the_order_page(self):
        self.client.force_login(make_staff("s2@example.com"))
        response = self.client.get(reverse("dashboard:order_detail", args=[self.ada_order.order_number]))
        self.assertContains(response, "Messages to the customer")
        self.assertContains(response, "Order received")


class WhatsAppTests(TestCase):
    """Guests get no email; staff send their messages on WhatsApp from the shop phone."""

    def setUp(self):
        self.staff = make_staff()

    def test_whatsapp_defaults_to_the_phone_or_can_be_different(self):
        same = make_order(self.staff)
        other = make_order(self.staff, customer_whatsapp="0809 999 9999")
        self.assertEqual(same.customer_whatsapp, "+2348031234567")
        self.assertEqual(other.customer_whatsapp, "+2348099999999")

    def test_link_opens_whatsapp_with_the_message_and_tracking_link(self):
        order = make_order(self.staff, customer_whatsapp="08099999999")
        link = Notification.objects.get(order=order).whatsapp_link
        self.assertTrue(link.startswith("https://wa.me/2348099999999?text="))
        self.assertIn(order.order_number, link)
        self.assertIn("track", link)

    def test_guest_messages_wait_on_the_dashboard_until_marked_sent(self):
        from apps.dashboard.queries import whatsapp_to_send

        order = make_order(self.staff)
        make_order(self.staff, account=make_user("ada@example.com"))  # account holder: not in the list
        note = Notification.objects.get(order=order)
        self.assertEqual(list(whatsapp_to_send()), [note])
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("dashboard:home")), "WhatsApp messages to send")
        self.client.post(reverse("dashboard:whatsapp_sent", args=[order.order_number, note.pk]), {"next": "home"})
        note.refresh_from_db()
        self.assertEqual(note.whatsapp_sent_by, self.staff)
        self.assertEqual(list(whatsapp_to_send()), [])

    def test_customers_cannot_mark_messages(self):
        order = make_order(self.staff)
        note = Notification.objects.get(order=order)
        self.client.force_login(make_user("ada@example.com"))
        response = self.client.post(reverse("dashboard:whatsapp_sent", args=[order.order_number, note.pk]))
        self.assertEqual(response.status_code, 403)
