"""
All money is recorded through these functions. Each one locks the order row first,
so two people recording money on the same order at the same moment are handled
one after the other, and the balance checks can't be beaten.
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.roles import is_shop_staff
from apps.audit.services import record
from apps.core.money import format_naira, to_money
from apps.core.numbers import RECEIPT, format_receipt_number, next_number
from apps.notifications.models import Notification
from apps.notifications.services import notify
from apps.orders.models import Order

from .models import Receipt, Transaction
from .queries import net_paid

K = Transaction.Kind


def _lock(order):
    return Order.objects.select_for_update().get(pk=order.pk)


def _positive_amount(amount):
    try:
        amount = to_money(amount)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Enter a valid amount.") from exc
    if amount <= 0:
        raise ValidationError("The amount must be more than ₦0.00.")
    return amount


def _check_method(method):
    if method not in Transaction.LIVE_METHODS:
        raise ValidationError("Choose how the money was paid.")


def _check_open(order):
    if order.status == Order.Status.CANCELLED:
        raise ValidationError("This order is cancelled. Money can't be recorded on it.")
    if order.status == Order.Status.COLLECTED:
        raise ValidationError("This order is closed. Nothing on it can be changed.")


def _issue_receipt(txn, kind, user):
    total = txn.order.get_total()
    return Receipt.objects.create(
        receipt_number=format_receipt_number(next_number(RECEIPT)),
        transaction=txn, kind=kind, issued_by=user,
        order_total_at_issue=total, balance_after=total - net_paid(txn.order),
    )


@transaction.atomic
def record_payment(user, order, *, amount, method, reference="", request=None):
    """Staff record money received. Part payments are fine; paying more than the balance is not."""
    if not is_shop_staff(user):
        raise PermissionDenied("Only shop staff can record payments.")
    order = _lock(order)
    _check_open(order)
    amount = _positive_amount(amount)
    _check_method(method)
    balance = order.get_total() - net_paid(order)
    if balance <= 0:
        raise ValidationError("Nothing is owed on this order.")
    if amount > balance:
        raise ValidationError(f"That is more than the balance of {format_naira(balance)}. "
                              "Overpayment isn't allowed.")
    txn = Transaction.objects.create(order=order, kind=K.PAYMENT, amount=amount, method=method,
                                     reference=(reference or "").strip(), recorded_by=user)
    receipt = _issue_receipt(txn, Receipt.Kind.PAYMENT, user)
    record("payment.record", actor=user, obj=order,
           details={"transaction": txn.pk, "amount": str(amount), "method": method,
                    "receipt": receipt.receipt_number}, request=request)
    notify(Notification.Kind.PAYMENT, order, receipt)
    return receipt


@transaction.atomic
def record_imported_payment(user, order, *, amount, paid_at, old_reference="", request=None):
    """
    Owner only, while importing an old record: money paid before this system.
    No receipt is issued (the customer had one from the old system). Can't exceed the total.
    """
    if not user.has_perm("accounts.import_records"):
        raise PermissionDenied("Only the owner can import old records.")
    order = _lock(order)
    if order.channel != Order.Channel.IMPORTED:
        raise ValidationError("Old payments can only be added to imported orders.")
    amount = _positive_amount(amount)
    if amount > order.get_total() - net_paid(order):
        raise ValidationError("The amount paid before can't be more than the order total.")
    txn = Transaction.objects.create(order=order, kind=K.PAYMENT, amount=amount, method=Transaction.Method.IMPORTED,
                                     reference=old_reference[:100], recorded_by=user, recorded_at=paid_at)
    record("payment.import", actor=user, obj=order,
           details={"transaction": txn.pk, "amount": str(amount), "old_reference": old_reference}, request=request)
    return txn


@transaction.atomic
def issue_refund(user, order, *, amount, method, reason, request=None):
    """Owner only. Pays money back to the customer and issues a numbered refund slip."""
    if not user.has_perm("accounts.issue_refund"):
        raise PermissionDenied("Only the owner can give refunds.")
    order = _lock(order)
    _check_open(order)
    amount = _positive_amount(amount)
    _check_method(method)
    if not (reason or "").strip():
        raise ValidationError("Give a reason for the refund.")
    paid = net_paid(order)
    if amount > paid:
        raise ValidationError(f"You can refund at most {format_naira(paid)}, the amount paid so far.")
    txn = Transaction.objects.create(order=order, kind=K.REFUND, amount=-amount, method=method,
                                     reason=reason.strip(), recorded_by=user)
    slip = _issue_receipt(txn, Receipt.Kind.REFUND, user)
    record("refund.issue", actor=user, obj=order,
           details={"transaction": txn.pk, "amount": str(amount), "method": method,
                    "reason": reason.strip(), "receipt": slip.receipt_number}, request=request)
    LARGE_REFUND_THRESHOLD = 10000  # ₦10,000
    if amount >= LARGE_REFUND_THRESHOLD:
        from apps.audit.alerts import alert_owner
        alert_owner(
            subject=f"Large refund issued — {format_naira(amount)}",
            body=(
                f"A refund of {format_naira(amount)} was issued by {user.full_name}.\n\n"
                f"Order: {order.order_number}\n"
                f"Reason: {reason.strip()}\n\n"
                "Review the transaction if this was unexpected."
            ),
        )
    notify(Notification.Kind.REFUND, order, slip)
    return slip


@transaction.atomic
def reverse_transaction(user, txn, *, reason, request=None):
    """
    Owner only. Cancels a payment or refund that was recorded by mistake, by adding an
    equal and opposite entry. Nothing is deleted. Reversals get no receipt.
    """
    if not user.has_perm("accounts.reverse_transaction"):
        raise PermissionDenied("Only the owner can reverse transactions.")
    order = _lock(txn.order)
    _check_open(order)
    txn = Transaction.objects.get(pk=txn.pk)
    if txn.kind == K.REVERSAL:
        raise ValidationError("A reversal can't itself be reversed.")
    if txn.is_reversed:
        raise ValidationError("This transaction has already been reversed.")
    if not (reason or "").strip():
        raise ValidationError("Give a reason for the reversal.")
    new_paid = net_paid(order) - txn.amount
    if new_paid < 0:
        raise ValidationError("Reverse the refunds on this order first. "
                              "Otherwise more would have gone out than came in.")
    if new_paid > order.get_total():
        raise ValidationError("This would leave the order overpaid.")
    reversal = Transaction.objects.create(order=order, kind=K.REVERSAL, amount=-txn.amount, reverses=txn,
                                          method=txn.method, reason=reason.strip(), recorded_by=user)
    record("transaction.reverse", actor=user, obj=order,
           details={"reversed": txn.pk, "reversal": reversal.pk, "amount": str(reversal.amount),
                    "reason": reason.strip()}, request=request)
    return reversal


def receipt_amount(receipt):
    """The amount to print: always positive (the heading says whether it is a refund)."""
    return abs(receipt.transaction.amount) if receipt else Decimal("0.00")


@transaction.atomic
def edit_transaction_note(user, txn, *, reference, reason, request=None):
    """
    Owner only. Updates the reference and reason on a payment or refund transaction,
    but only while the order is still open (not Collected or Cancelled).
    Reversals have no editable fields. The amount and method are never changed here;
    use reverse + re-record for corrections to the amount.
    """
    if not user.has_perm("accounts.reverse_transaction"):
        raise PermissionDenied("Only the owner can edit transaction details.")

    order = _lock(txn.order)
    _check_open(order)

    txn = Transaction.objects.get(pk=txn.pk)
    if txn.kind == K.REVERSAL:
        raise ValidationError("Reversal entries have no editable fields. "
                              "To correct the amount, reverse this transaction and record a new one.")
    if txn.is_reversed:
        raise ValidationError("This transaction has already been reversed and cannot be edited.")

    before = {"reference": txn.reference, "reason": txn.reason}
    # AppendOnlyModel.save() blocks updates on existing rows, so we go direct to SQL here.
    # This is intentional and the only place in the codebase where this is allowed.
    Transaction.objects.filter(pk=txn.pk).update(
        reference=(reference or "").strip(),
        reason=(reason or "").strip(),
    )
    after = {"reference": (reference or "").strip(), "reason": (reason or "").strip()}
    record("transaction.edit_note", actor=user, obj=order,
           details={"transaction": txn.pk, "before": before, "after": after}, request=request)
    return Transaction.objects.get(pk=txn.pk)
