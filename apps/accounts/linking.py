"""
Linking guest orders to customer accounts. Never automatic.

1. Finding orders:
   - find_guest_orders(user): guest orders with the customer's VERIFIED email. Safe to list.
   - Phone matches are never listed (anyone can type any phone into their profile, so a list
     would show strangers' orders). The customer types the order number from their drop-off
     ticket instead: claim_by_number(user, number).
2. confirm_link(user, order): the customer says "this is mine".
   - email match: linked now (the email is verified, so it proves ownership)
   - phone-only match: waits for staff, because phones are not verified until SMS exists
3. approve_link / reject_link: staff decide phone-only requests.
Every step is written to the audit log.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record

from .models import GuestLinkRequest

R = GuestLinkRequest


def match_type(user, order):
    """How this guest order matches the customer: 'email', 'phone' or None."""
    if order.customer_email and order.customer_email.strip().lower() == user.email:
        return R.Match.EMAIL
    if user.phone and order.customer_phone == user.phone:
        return R.Match.PHONE
    return None


def find_guest_orders(user):
    """Guest orders with this customer's verified email that they haven't asked about yet."""
    from apps.orders.models import Order

    if not user.email_verified_at:
        return Order.objects.none()
    return (Order.objects.filter(customer__isnull=True, customer_email__iexact=user.email)
            .exclude(link_requests__user=user))


NO_MATCH = ("We couldn't match that order to your account's email or phone number. "
            "Check the number on your drop-off ticket, or ask at the shop.")


def claim_by_number(user, order_number, request=None):
    """
    The customer types an order number from their ticket. The same message is shown whether
    the order doesn't exist, isn't theirs, or is on someone else's account, so nothing leaks.
    """
    from apps.orders.models import Order

    order = Order.objects.filter(order_number=order_number).first()
    if order is not None and order.customer_id == user.pk:
        raise ValidationError("This order is already in your account.")
    if order is None or order.customer_id is not None or match_type(user, order) is None:
        raise ValidationError(NO_MATCH)
    return confirm_link(user, order, request=request)


def _lock_order(order):
    from apps.orders.models import Order

    return Order.objects.select_for_update().get(pk=order.pk)


def _attach(order, user):
    order.customer = user
    order.save(update_fields=["customer"])


@transaction.atomic
def confirm_link(user, order, request=None):
    """The customer confirms a found order is theirs. Returns the GuestLinkRequest."""
    if not user.is_authenticated or not user.email_verified_at:
        raise PermissionDenied("Verify your email first.")
    order = _lock_order(order)
    if order.customer_id is not None:
        raise ValidationError("This order is already linked to an account.")
    how = match_type(user, order)
    if how is None:
        raise ValidationError("This order's email or phone doesn't match your account.")
    if R.objects.filter(user=user, order=order).exists():
        raise ValidationError("You have already asked about this order. Ask at the shop if you need help.")

    if how == R.Match.EMAIL:
        link = R.objects.create(user=user, order=order, match_type=how, status=R.Status.LINKED)
        _attach(order, user)
        record("guest_link.linked", actor=user, obj=order,
               details={"match": how, "request_id": link.pk, "decided_by": "customer (verified email)"},
               request=request)
    else:
        link = R.objects.create(user=user, order=order, match_type=how, status=R.Status.AWAITING_STAFF)
        record("guest_link.requested", actor=user, obj=order,
               details={"match": how, "request_id": link.pk}, request=request)
    return link


def _lock_request(link, staff):
    if not staff.has_perm("accounts.approve_guest_link"):
        raise PermissionDenied("Only shop staff can decide link requests.")
    link = R.objects.select_for_update().get(pk=link.pk)
    if link.status != R.Status.AWAITING_STAFF:
        raise ValidationError("This request has already been decided.")
    return link


def _decide(link, staff, status, note):
    link.status = status
    link.reviewed_by = staff
    link.reviewed_at = timezone.now()
    link.review_note = note
    link.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note"])


@transaction.atomic
def approve_link(staff, link, note="", request=None):
    """Staff confirm a phone-only match (e.g. after checking with the customer)."""
    link = _lock_request(link, staff)
    order = _lock_order(link.order)
    if order.customer_id is not None:
        raise ValidationError("This order is already linked to an account. Reject the request instead.")
    _decide(link, staff, R.Status.LINKED, note.strip())
    _attach(order, link.user)
    record("guest_link.approved", actor=staff, obj=order,
           details={"request_id": link.pk, "customer": link.user.email, "note": note.strip()}, request=request)
    return link


@transaction.atomic
def reject_link(staff, link, reason, request=None):
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason.")
    link = _lock_request(link, staff)
    _decide(link, staff, R.Status.REJECTED, reason)
    record("guest_link.rejected", actor=staff, obj=link.order,
           details={"request_id": link.pk, "customer": link.user.email, "reason": reason}, request=request)
    return link
