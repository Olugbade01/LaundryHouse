"""Guest-order linking: never automatic, email links on confirmation, phone needs staff."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts import linking
from apps.accounts.models import GuestLinkRequest as R
from apps.audit.models import AuditLog
from apps.core.testing.factories import make_order, make_staff, make_user


def customer(email="ada@example.com", phone="+2348031234567", verified=True):
    user = make_user(email, verified=verified)
    user.phone = phone
    user.save(update_fields=["phone"])
    return user


class FindTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.user = customer()

    def test_lists_email_matches_only_and_never_links_by_itself(self):
        by_email = make_order(self.staff, customer_phone="08099999999", customer_email="ADA@example.com")
        make_order(self.staff, customer_phone="0803 123 4567")  # phone match: never listed
        make_order(self.staff, customer_phone="08011111111")  # someone else
        found = set(linking.find_guest_orders(self.user))
        self.assertEqual(found, {by_email})
        by_email.refresh_from_db()
        self.assertIsNone(by_email.customer)  # finding is not linking

    def test_unverified_customers_find_nothing(self):
        make_order(self.staff, customer_phone="08031234567")
        user = customer("new@example.com", verified=False)
        self.assertFalse(linking.find_guest_orders(user).exists())

    def test_orders_already_on_an_account_or_already_asked_about_are_not_shown(self):
        other = make_user("other@example.com")
        make_order(self.staff, account=other, customer_email="ada@example.com")  # already someone's
        asked = make_order(self.staff, customer_email="ada@example.com")
        linking.confirm_link(self.user, asked)
        self.assertFalse(linking.find_guest_orders(self.user).exists())


class ClaimByNumberTests(TestCase):
    """Typing the order number from the drop-off ticket."""

    def setUp(self):
        self.staff = make_staff()
        self.user = customer()

    def test_phone_match_by_ticket_number_waits_for_staff(self):
        order = make_order(self.staff)
        link = linking.claim_by_number(self.user, order.order_number)
        self.assertEqual((link.order, link.status), (order, R.Status.AWAITING_STAFF))

    def test_the_same_message_for_missing_wrong_and_taken_orders(self):
        not_mine = make_order(self.staff, customer_phone="08011111111")
        taken = make_order(self.staff, account=make_user("other@example.com"))
        messages = set()
        for number in ["ALH-999999", not_mine.order_number, taken.order_number]:
            with self.assertRaises(ValidationError) as ctx:
                linking.claim_by_number(self.user, number)
            messages.add(ctx.exception.messages[0])
        self.assertEqual(messages, {linking.NO_MATCH})
        self.assertFalse(R.objects.exists())


class ConfirmTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.user = customer()

    def test_email_match_links_on_confirmation_and_is_audited(self):
        order = make_order(self.staff, customer_phone="08099999999", customer_email="ada@example.com")
        link = linking.confirm_link(self.user, order)
        order.refresh_from_db()
        self.assertEqual(order.customer, self.user)
        self.assertEqual((link.status, link.match_type), (R.Status.LINKED, R.Match.EMAIL))
        self.assertTrue(AuditLog.objects.filter(action="guest_link.linked", object_id=str(order.pk)).exists())

    def test_phone_only_match_waits_for_staff(self):
        order = make_order(self.staff)
        link = linking.confirm_link(self.user, order)
        order.refresh_from_db()
        self.assertIsNone(order.customer)
        self.assertEqual((link.status, link.match_type), (R.Status.AWAITING_STAFF, R.Match.PHONE))
        self.assertTrue(AuditLog.objects.filter(action="guest_link.requested").exists())

    def test_cannot_claim_an_order_that_does_not_match(self):
        order = make_order(self.staff, customer_phone="08011111111")
        with self.assertRaises(ValidationError):
            linking.confirm_link(self.user, order)
        self.assertFalse(R.objects.exists())

    def test_cannot_claim_an_order_already_on_an_account(self):
        order = make_order(self.staff, account=make_user("other@example.com"))
        with self.assertRaises(ValidationError):
            linking.confirm_link(self.user, order)

    def test_unverified_customer_cannot_confirm(self):
        user = customer("new@example.com", verified=False)
        with self.assertRaises(PermissionDenied):
            linking.confirm_link(user, make_order(self.staff))

    def test_asking_twice_is_refused(self):
        order = make_order(self.staff)
        linking.confirm_link(self.user, order)
        with self.assertRaises(ValidationError):
            linking.confirm_link(self.user, order)


class StaffDecisionTests(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.user = customer()
        self.order = make_order(self.staff)
        self.link = linking.confirm_link(self.user, self.order)

    def test_staff_approval_links_the_order(self):
        linking.approve_link(self.staff, self.link, note="Called the number, confirmed")
        self.order.refresh_from_db()
        self.link.refresh_from_db()
        self.assertEqual(self.order.customer, self.user)
        self.assertEqual((self.link.status, self.link.reviewed_by), (R.Status.LINKED, self.staff))
        self.assertTrue(AuditLog.objects.filter(action="guest_link.approved", actor=self.staff).exists())

    def test_rejection_needs_a_reason_and_leaves_the_order_alone(self):
        with self.assertRaises(ValidationError):
            linking.reject_link(self.staff, self.link, "  ")
        linking.reject_link(self.staff, self.link, "Customer at the shop says it isn't theirs")
        self.order.refresh_from_db()
        self.link.refresh_from_db()
        self.assertIsNone(self.order.customer)
        self.assertEqual(self.link.status, R.Status.REJECTED)
        self.assertTrue(AuditLog.objects.filter(action="guest_link.rejected").exists())

    def test_customers_cannot_approve_their_own_request(self):
        with self.assertRaises(PermissionDenied):
            linking.approve_link(self.user, self.link)
        self.order.refresh_from_db()
        self.assertIsNone(self.order.customer)

    def test_a_decided_request_cannot_be_decided_again(self):
        linking.reject_link(self.staff, self.link, "Not theirs")
        with self.assertRaises(ValidationError):
            linking.approve_link(self.staff, self.link)

    def test_approval_is_refused_if_the_order_was_linked_meanwhile(self):
        rival = customer("rival@example.com")
        rival_link = linking.confirm_link(rival, self.order)
        linking.approve_link(self.staff, rival_link)
        with self.assertRaises(ValidationError):
            linking.approve_link(self.staff, self.link)
        self.order.refresh_from_db()
        self.assertEqual(self.order.customer, rival)
