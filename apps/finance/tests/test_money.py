from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase

from apps.audit.models import AuditLog
from apps.core.append_only import AppendOnlyError
from apps.core.testing.factories import make_order, make_owner, make_price, make_staff, make_user
from apps.finance import services as finance
from apps.finance.models import Receipt, Transaction
from apps.finance.queries import order_money
from apps.orders import services as orders
from apps.orders.models import Order

D = Decimal
CASH, POS, BANK = "cash", "pos", "bank_transfer"


class MoneyTestCase(TestCase):
    def setUp(self):
        self.staff = make_staff()
        self.owner = make_owner()
        # 12 shirts at ₦500 = ₦6,000
        self.order = make_order(self.staff, items=[(make_price("Shirt", "500"), 12)])

    def pay(self, amount, method=CASH, user=None, order=None):
        return finance.record_payment(user or self.staff, order or self.order, amount=amount, method=method)

    def money(self):
        return order_money(self.order)


class BalanceTests(MoneyTestCase):
    def test_balance_before_any_payment_is_the_total(self):
        money = self.money()
        self.assertEqual((money["total"], money["net_paid"], money["balance"]),
                         (D("6000.00"), D("0.00"), D("6000.00")))

    def test_part_payments_in_instalments(self):
        self.pay("2000", CASH)
        self.pay("1500.50", POS)
        self.assertEqual(self.money()["balance"], D("2499.50"))
        self.pay("2499.50", BANK)
        money = self.money()
        self.assertEqual((money["total"], money["net_paid"], money["balance"]),
                         (D("6000.00"), D("6000.00"), D("0.00")))

    def test_with_balance_matches_and_does_not_double_count(self):
        # Several items AND several payments: a join would multiply the sums.
        orders.add_item(self.staff, self.order, price_id=make_price("Gown", "2500").pk, quantity=2)
        self.pay("1000")
        self.pay("2000")
        annotated = Order.objects.with_balance().get(pk=self.order.pk)
        self.assertEqual((annotated.total, annotated.net_paid, annotated.balance),
                         (D("11000.00"), D("3000.00"), D("8000.00")))
        self.assertEqual(annotated.balance, self.money()["balance"])

    def test_balance_after_refund_and_reversal(self):
        self.pay("6000")
        finance.issue_refund(self.owner, self.order, amount="1000", method=CASH, reason="Late delivery")
        self.assertEqual(self.money()["net_paid"], D("5000.00"))
        refund = Transaction.objects.get(kind="refund")
        finance.reverse_transaction(self.owner, refund, reason="Refund entered by mistake")
        self.assertEqual(self.money()["net_paid"], D("6000.00"))


class PaymentRuleTests(MoneyTestCase):
    def test_overpayment_is_refused(self):
        self.pay("5000")
        with self.assertRaisesMessage(ValidationError, "₦1,000.00"):
            self.pay("1000.01")
        self.pay("1000")
        with self.assertRaisesMessage(ValidationError, "Nothing is owed"):
            self.pay("1")

    def test_invalid_amounts_and_methods(self):
        for amount, method in [("0", CASH), ("-50", CASH), ("abc", CASH), ("100", ""), ("100", "cheque")]:
            with self.subTest(amount=amount, method=method), self.assertRaises(ValidationError):
                self.pay(amount, method)
        self.assertFalse(Transaction.objects.exists())

    def test_customers_cannot_record_payments(self):
        with self.assertRaises(PermissionDenied):
            self.pay("100", user=make_user())

    def test_no_money_on_cancelled_orders(self):
        orders.cancel_order(self.owner, self.order, "Duplicate")
        with self.assertRaises(ValidationError):
            self.pay("100")

    def test_payment_is_audited(self):
        self.pay("100")
        self.assertTrue(AuditLog.objects.filter(action="payment.record", object_id=str(self.order.pk)).exists())


class ReceiptTests(MoneyTestCase):
    def test_receipts_and_refund_slips_share_one_gap_free_sequence(self):
        r1 = self.pay("1000")
        r2 = self.pay("2000")
        slip = finance.issue_refund(self.owner, self.order, amount="500", method=CASH, reason="Damaged shirt")
        self.assertEqual([r1.receipt_number, r2.receipt_number, slip.receipt_number],
                         ["ALH-R-000001", "ALH-R-000002", "ALH-R-000003"])
        self.assertEqual((r1.kind, slip.kind), (Receipt.Kind.PAYMENT, Receipt.Kind.REFUND))

    def test_refused_payment_does_not_use_up_a_number(self):
        with self.assertRaises(ValidationError):
            self.pay("999999")
        self.assertEqual(self.pay("100").receipt_number, "ALH-R-000001")

    def test_receipt_keeps_the_balance_at_the_time(self):
        first = self.pay("1000")
        self.pay("2000")
        first.refresh_from_db()
        self.assertEqual((first.order_total_at_issue, first.balance_after), (D("6000.00"), D("5000.00")))

    def test_reversal_gets_no_receipt(self):
        payment = self.pay("1000").transaction
        reversal = finance.reverse_transaction(self.owner, payment, reason="Wrong order")
        self.assertFalse(Receipt.objects.filter(transaction=reversal).exists())
        self.assertEqual(Receipt.objects.count(), 1)


class RefundAndReversalTests(MoneyTestCase):
    def test_only_owner_can_refund_or_reverse(self):
        payment = self.pay("1000").transaction
        with self.assertRaises(PermissionDenied):
            finance.issue_refund(self.staff, self.order, amount="100", method=CASH, reason="x")
        with self.assertRaises(PermissionDenied):
            finance.reverse_transaction(self.staff, payment, reason="x")

    def test_refund_rules(self):
        self.pay("1000")
        with self.assertRaises(ValidationError):  # more than paid
            finance.issue_refund(self.owner, self.order, amount="1000.01", method=CASH, reason="x")
        with self.assertRaises(ValidationError):  # no reason
            finance.issue_refund(self.owner, self.order, amount="100", method=CASH, reason=" ")
        slip = finance.issue_refund(self.owner, self.order, amount="400", method=BANK, reason="Stain not removed")
        self.assertEqual(slip.transaction.amount, D("-400.00"))
        self.assertTrue(AuditLog.objects.filter(action="refund.issue").exists())

    def test_reversal_rules(self):
        payment = self.pay("1000").transaction
        reversal = finance.reverse_transaction(self.owner, payment, reason="Recorded on wrong order")
        self.assertEqual((reversal.amount, reversal.reverses), (D("-1000.00"), payment))
        with self.assertRaisesMessage(ValidationError, "already been reversed"):
            finance.reverse_transaction(self.owner, payment, reason="again")
        with self.assertRaisesMessage(ValidationError, "can't itself be reversed"):
            finance.reverse_transaction(self.owner, reversal, reason="undo")
        with self.assertRaises(ValidationError):
            finance.reverse_transaction(self.owner, self.pay("100").transaction, reason=" ")
        self.assertTrue(AuditLog.objects.filter(action="transaction.reverse").exists())

    def test_reversal_cannot_leave_more_out_than_in(self):
        payment = self.pay("1000").transaction
        finance.issue_refund(self.owner, self.order, amount="1000", method=CASH, reason="Cancelled job")
        with self.assertRaisesMessage(ValidationError, "Reverse the refunds"):
            finance.reverse_transaction(self.owner, payment, reason="mistake")


class LedgerIsPermanentTests(MoneyTestCase):
    def test_transactions_and_receipts_cannot_be_changed_or_deleted(self):
        receipt = self.pay("1000")
        txn = receipt.transaction
        for obj in (txn, receipt):
            with self.subTest(obj=obj), self.assertRaises(AppendOnlyError):
                obj.delete()
        txn.amount = D("1")
        with self.assertRaises(AppendOnlyError):
            txn.save()
        with self.assertRaises(AppendOnlyError):
            Transaction.objects.update(amount=1)
        with self.assertRaises(AppendOnlyError):
            Receipt.objects.all().delete()

    def test_database_blocks_raw_sql_changes(self):
        self.pay("1000")
        for sql in ["UPDATE finance_transaction SET amount = 1", "DELETE FROM finance_transaction",
                    "UPDATE finance_receipt SET receipt_number = 'X'", "DELETE FROM finance_receipt"]:
            with self.subTest(sql=sql), self.assertRaises(DatabaseError):
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(sql)
        self.assertEqual(Transaction.objects.get().amount, D("1000.00"))

    def test_database_refuses_badly_shaped_rows(self):
        # e.g. a "payment" with a negative amount, if code ever skipped the services
        with self.assertRaises(IntegrityError), transaction.atomic():
            Transaction.objects.create(order=self.order, kind="payment", amount=D("-5"), method=CASH,
                                       recorded_by=self.staff)


class OrderRulesWithMoneyTests(MoneyTestCase):
    def setUp(self):
        super().setUp()
        self.item = self.order.items.get()

    def test_after_a_payment_only_owner_edits_items_even_if_reversed(self):
        orders.update_item(self.staff, self.item, quantity=10, description="")  # fine before payment
        payment = self.pay("100").transaction
        with self.assertRaises(PermissionDenied):
            orders.update_item(self.staff, self.item, quantity=11, description="")
        finance.reverse_transaction(self.owner, payment, reason="mistake")
        with self.assertRaises(PermissionDenied):
            orders.update_item(self.staff, self.item, quantity=11, description="")
        orders.update_item(self.owner, self.item, quantity=11, description="")
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 11)

    def test_total_cannot_drop_below_what_was_paid(self):
        self.pay("6000")
        with self.assertRaisesMessage(ValidationError, "Give a refund first"):
            orders.update_item(self.owner, self.item, quantity=10, description="")
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 12)
        finance.issue_refund(self.owner, self.order, amount="1000", method=CASH, reason="2 shirts not done")
        orders.update_item(self.owner, self.item, quantity=10, description="")
        self.assertEqual(self.money()["balance"], D("0.00"))

    def test_cancel_needs_payments_refunded_first(self):
        self.pay("1000")
        with self.assertRaisesMessage(ValidationError, "Refund or reverse"):
            orders.cancel_order(self.owner, self.order, "Customer changed mind")
        finance.issue_refund(self.owner, self.order, amount="1000", method=CASH, reason="Cancelling")
        orders.cancel_order(self.owner, self.order, "Customer changed mind")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.CANCELLED)
