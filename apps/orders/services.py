"""
All changes to orders go through these functions, never directly from views.
Each one checks permissions, locks the order row, and writes history/audit rows.
Permission problems raise PermissionDenied; broken business rules raise ValidationError.
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.roles import is_shop_staff
from apps.audit.services import record
from apps.catalog.models import Service
from apps.core.numbers import ORDER, format_order_number, next_number
from apps.core.phones import normalize_phone
from apps.finance.queries import has_any_payment, net_paid

from .models import Order, OrderItem, OrderStatusHistory

S = Order.Status

# Status changes staff can make by hand. Stepping back one step is allowed to fix mistakes.
# "Delivered/Collected" is set automatically when everything is collected (Phase 4).
# "Cancelled" goes through cancel_order() (owner only).
MANUAL_TRANSITIONS = {
    S.RECEIVED: [S.PROCESSING],
    S.PROCESSING: [S.READY, S.RECEIVED],
    S.READY: [S.PROCESSING],
}
CLOSED = [S.COLLECTED, S.CANCELLED]


def order_has_payment(order):
    """True once any payment has ever been recorded (even if later reversed)."""
    return has_any_payment(order)


def _check_total_covers_payments(order):
    """After an item change, the total may not drop below what has been paid."""
    if order.get_total() < net_paid(order):
        raise ValidationError("The new total would be less than what has been paid. "
                              "Give a refund first, then change the items.")


def _require_staff(user):
    if not is_shop_staff(user):
        raise PermissionDenied("Only shop staff can do this.")


def _lock(order):
    """Re-read the order with a row lock so two people can't change it at once."""
    return Order.objects.select_for_update().get(pk=order.pk)


def _set_status(order, to_status, user, note=""):
    from_status = order.status
    order.status = to_status
    order.save(update_fields=["status"])
    OrderStatusHistory.objects.create(order=order, from_status=from_status, to_status=to_status,
                                      changed_by=user, note=note)


def allowed_next_statuses(order):
    return MANUAL_TRANSITIONS.get(order.status, [])


def can_edit_items(user, order):
    """Staff may edit items until a payment exists; after that, only the owner."""
    if order.status in CLOSED or not is_shop_staff(user):
        return False
    return not order_has_payment(order) or user.has_perm("accounts.edit_paid_order_items")


def _ensure_can_edit_items(user, order):
    _require_staff(user)
    if order.status in CLOSED:
        raise ValidationError(f"Items can't be changed on a {order.get_status_display().lower()} order.")
    if not can_edit_items(user, order):
        raise PermissionDenied("A payment has been recorded, so only the owner can change items.")


def _add_item(order, service_id, quantity, description=""):
    # Price comes from the catalog, read fresh from the database, never from the form.
    service = Service.objects.filter(pk=service_id, is_active=True).first()
    if service is None:
        raise ValidationError("That service is not available.")
    if int(quantity) < 1:
        raise ValidationError("Quantity must be at least 1.")
    return OrderItem.objects.create(order=order, service=service, quantity=int(quantity),
                                    description=(description or "").strip(), unit_price=service.current_price)


@transaction.atomic
def create_order(user, *, customer_name, customer_phone, items, customer_email="", account=None,
                 branch=None, notes="", request=None):
    """
    Staff create a walk-in order. `account` links it to a customer account; leave it empty
    for a guest order. `items` is a list of dicts: service_id, quantity, description.
    """
    _require_staff(user)
    if not (customer_name or "").strip():
        raise ValidationError("Enter the customer's name.")
    try:
        phone = normalize_phone(customer_phone)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if not items:
        raise ValidationError("Add at least one item.")
    if account is not None and not account.is_active:
        raise ValidationError("That customer account is not active.")

    order = Order.objects.create(
        order_number=format_order_number(next_number(ORDER)),
        customer=account,
        customer_name=customer_name.strip(),
        customer_phone=phone,
        customer_email=(customer_email or (account.email if account else "")).strip().lower(),
        channel=Order.Channel.WALK_IN,
        branch=branch,
        created_by=user,
        notes=(notes or "").strip(),
    )
    for item in items:
        _add_item(order, item["service_id"], item["quantity"], item.get("description", ""))
    OrderStatusHistory.objects.create(order=order, from_status="", to_status=S.RECEIVED, changed_by=user,
                                      note="Order created")
    record("order.create", actor=user, obj=order,
           details={"order_number": order.order_number, "guest": account is None}, request=request)
    return order


@transaction.atomic
def add_item(user, order, *, service_id, quantity, description="", request=None):
    order = _lock(order)
    _ensure_can_edit_items(user, order)
    item = _add_item(order, service_id, quantity, description)
    record("order.item_add", actor=user, obj=order,
           details={"item": item.pk, "service": item.service.name, "quantity": item.quantity,
                    "unit_price": str(item.unit_price)}, request=request)
    return item


@transaction.atomic
def update_item(user, item, *, quantity, description, request=None):
    """Quantity and description only. The price stays as it was when the item was added."""
    order = _lock(item.order)
    _ensure_can_edit_items(user, order)
    item = OrderItem.objects.get(pk=item.pk, order=order)
    if int(quantity) < 1:
        raise ValidationError("Quantity must be at least 1.")
    before = {"quantity": item.quantity, "description": item.description}
    item.quantity, item.description = int(quantity), (description or "").strip()
    item.save(update_fields=["quantity", "description"])
    _check_total_covers_payments(order)
    record("order.item_update", actor=user, obj=order,
           details={"item": item.pk, "before": before,
                    "after": {"quantity": item.quantity, "description": item.description}}, request=request)
    return item


@transaction.atomic
def remove_item(user, item, request=None):
    order = _lock(item.order)
    _ensure_can_edit_items(user, order)
    item = OrderItem.objects.get(pk=item.pk, order=order)
    if order.items.count() == 1:
        raise ValidationError("An order needs at least one item. Cancel the order instead.")
    details = {"item": item.pk, "service": item.service.name, "quantity": item.quantity,
               "unit_price": str(item.unit_price)}
    item.delete()
    _check_total_covers_payments(order)
    record("order.item_remove", actor=user, obj=order, details=details, request=request)


@transaction.atomic
def change_status(user, order, to_status, note="", request=None):
    _require_staff(user)
    order = _lock(order)
    if to_status not in allowed_next_statuses(order):
        raise ValidationError(
            f"Can't change from {order.get_status_display()} to {S(to_status).label} here.")
    from_status = order.status
    _set_status(order, to_status, user, note)
    record("order.status", actor=user, obj=order, details={"from": from_status, "to": to_status},
           request=request)
    return order


@transaction.atomic
def cancel_order(user, order, reason, request=None):
    """Owner only. Any payments must be refunded or reversed first."""
    if not user.has_perm("accounts.cancel_order"):
        raise PermissionDenied("Only the owner can cancel orders.")
    order = _lock(order)
    if order.status in CLOSED:
        raise ValidationError(f"This order is already {order.get_status_display().lower()}.")
    if not (reason or "").strip():
        raise ValidationError("Give a reason for cancelling.")
    if net_paid(order) != 0:
        raise ValidationError("Refund or reverse the payments on this order before cancelling it.")
    from_status = order.status
    _set_status(order, S.CANCELLED, user, reason.strip())
    record("order.cancel", actor=user, obj=order, details={"from": from_status, "reason": reason.strip()},
           request=request)
    return order
