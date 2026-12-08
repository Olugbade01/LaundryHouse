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
from apps.core.money import format_naira
from apps.core.numbers import ORDER, format_order_number, next_number
from apps.core.phones import normalize_phone
from apps.finance.queries import has_any_payment, net_paid
from apps.notifications.models import Notification
from apps.notifications.services import notify

from .models import Collection, CollectionApproval, CollectionLine, Order, OrderItem, OrderStatusHistory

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
                 branch=None, notes="", customer_whatsapp="", request=None):
    """
    Staff create a walk-in order. `account` links it to a customer account; leave it empty
    for a guest order. `items` is a list of dicts: service_id, quantity, description.
    `customer_whatsapp` defaults to the phone number.
    """
    _require_staff(user)
    if not (customer_name or "").strip():
        raise ValidationError("Enter the customer's name.")
    try:
        phone = normalize_phone(customer_phone)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    try:
        whatsapp = normalize_phone(customer_whatsapp) if (customer_whatsapp or "").strip() else phone
    except ValueError as exc:
        raise ValidationError(f"WhatsApp number: {exc}") from exc
    if not items:
        raise ValidationError("Add at least one item.")
    if account is not None and not account.is_active:
        raise ValidationError("That customer account is not active.")

    order = Order.objects.create(
        order_number=format_order_number(next_number(ORDER)),
        customer=account,
        customer_name=customer_name.strip(),
        customer_phone=phone,
        customer_whatsapp=whatsapp,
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
    notify(Notification.Kind.RECEIVED, order)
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
    collected = _collected(item)
    if int(quantity) < collected:
        raise ValidationError(f"{collected} of this item were already handed over, so the quantity "
                              f"can't be less than {collected}.")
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
    if _collected(item):
        raise ValidationError("Some of this item were already handed over, so it can't be removed.")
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
    if to_status == S.READY:
        notify(Notification.Kind.READY, order)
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
    if order.collections.exists():
        raise ValidationError("Items on this order were already handed over, so it can't be cancelled.")
    from_status = order.status
    _set_status(order, S.CANCELLED, user, reason.strip())
    record("order.cancel", actor=user, obj=order, details={"from": from_status, "reason": reason.strip()},
           request=request)
    notify(Notification.Kind.CANCELLED, order)
    return order


# ---------- Collection (handing items back to the customer) ----------

def _collected(item):
    return OrderItem.objects.with_collected().get(pk=item.pk).collected


def _balance(order):
    return order.get_total() - net_paid(order)


def usable_approval(order):
    """
    The owner's approval to hand over items while money is owed, if there is one that is
    unused and the balance hasn't gone up since it was given.
    """
    approval = order.collection_approvals.filter(used_by__isnull=True).first()
    if approval and _balance(order) <= approval.balance_at_approval:
        return approval
    return None


@transaction.atomic
def approve_collection(user, order, reason, request=None):
    """Owner only: allow one hand-over while money is still owed."""
    if not user.has_perm("accounts.approve_collection_with_balance"):
        raise PermissionDenied("Only the owner can approve collection while money is owed.")
    order = _lock(order)
    if order.status in CLOSED:
        raise ValidationError(f"This order is already {order.get_status_display().lower()}.")
    balance = _balance(order)
    if balance <= 0:
        raise ValidationError("Nothing is owed, so no approval is needed.")
    if not (reason or "").strip():
        raise ValidationError("Give a reason for allowing collection before payment.")
    approval = CollectionApproval.objects.create(order=order, approved_by=user, balance_at_approval=balance,
                                                 reason=reason.strip())
    record("order.collection_approved", actor=user, obj=order,
           details={"approval": approval.pk, "balance": str(balance), "reason": reason.strip()}, request=request)
    return approval


@transaction.atomic
def collect_items(user, order, *, quantities, collected_by_name, note="", request=None):
    """
    Record a hand-over. `quantities` maps order item id -> how many are taken now.
    Refused while money is owed, unless the owner has approved this hand-over.
    Collecting the last item does NOT close the order: the owner does that with close_order().
    """
    _require_staff(user)
    order = _lock(order)
    if order.status in CLOSED:
        raise ValidationError(f"This order is {order.get_status_display().lower()}.")
    if not (collected_by_name or "").strip():
        raise ValidationError("Enter the name of the person collecting.")

    items = {item.pk: item for item in order.items.with_collected()}
    lines = []
    for item_id, qty in quantities.items():
        qty = int(qty or 0)
        if qty == 0:
            continue
        item = items.get(int(item_id))
        if item is None:
            raise ValidationError("That item is not on this order.")
        if qty < 0 or qty > item.remaining:
            raise ValidationError(f"{item.service.name}: you can hand over at most {item.remaining}.")
        lines.append((item, qty))
    if not lines:
        raise ValidationError("Enter how many of each item are being collected.")

    approval = None
    balance = _balance(order)
    if balance > 0:
        approval = usable_approval(order)
        if approval is None:
            raise ValidationError(f"{format_naira(balance)} is still owed. Items can be collected once "
                                  "it is paid, or if the owner approves.")

    collection = Collection.objects.create(order=order, handed_over_by=user, approval=approval,
                                           collected_by_name=collected_by_name.strip(), note=(note or "").strip())
    for item, qty in lines:
        CollectionLine.objects.create(collection=collection, order_item=item, quantity=qty)
    record("order.collect", actor=user, obj=order,
           details={"collection": collection.pk, "lines": {str(i.pk): q for i, q in lines},
                    "with_approval": approval.pk if approval else None}, request=request)
    return collection


# ---------- Closing (owner approval; after this nothing on the order can change) ----------

def close_problems(order):
    """Reasons the order can't be closed yet. An empty list means it is ready to close."""
    if order.status in CLOSED:
        return [f"The order is already {order.get_status_display().lower()}."]
    problems = []
    remaining = sum(i.remaining for i in order.items.with_collected())
    if remaining:
        problems.append(f"{remaining} item{'s' if remaining != 1 else ''} not yet handed over.")
    balance = _balance(order)
    if balance > 0:
        problems.append(f"{format_naira(balance)} is still owed.")
    return problems


def is_ready_to_close(order):
    return not close_problems(order)


@transaction.atomic
def close_order(user, order, note="", request=None):
    """
    Owner only. Marks the order Delivered/Collected once every item is handed over and
    nothing is owed. After this, nothing on the order can change (items, money, hand-overs, status).
    """
    if not user.has_perm("accounts.close_order"):
        raise PermissionDenied("Only the owner can close orders.")
    order = _lock(order)
    problems = close_problems(order)
    if problems:
        raise ValidationError(" ".join(problems))
    from_status = order.status
    _set_status(order, S.COLLECTED, user, (note or "").strip() or "Closed by the owner")
    record("order.close", actor=user, obj=order, details={"from": from_status, "note": (note or "").strip()},
           request=request)
    return order


# ---------- Importing an old record (owner only, see apps/importer) ----------

@transaction.atomic
def create_imported_order(user, *, customer_name, customer_phone, customer_whatsapp="", customer_email="",
                          created_at, status, items, notes="", old_reference="", request=None):
    """
    An order typed in from an old invoice or the paper book. Differences from create_order:
    - prices are the ones on the old record (the owner types them), not today's catalog prices
    - items already handed over before this system are recorded as one hand-over
    - no "order received" message is sent to the customer
    It still gets a normal ALH- number and follows every rule from here on.
    `items`: dicts with service_id, quantity, unit_price, description, collected.
    """
    if not user.has_perm("accounts.import_records"):
        raise PermissionDenied("Only the owner can import old records.")
    if status not in (S.RECEIVED, S.PROCESSING, S.READY):
        raise ValidationError("Choose Received, Processing or Ready for collection.")
    if not (customer_name or "").strip():
        raise ValidationError("Enter the customer's name.")
    try:
        phone = normalize_phone(customer_phone)
        whatsapp = normalize_phone(customer_whatsapp) if (customer_whatsapp or "").strip() else phone
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if not items:
        raise ValidationError("Add at least one item.")

    order = Order.objects.create(
        order_number=format_order_number(next_number(ORDER)),
        customer_name=customer_name.strip(), customer_phone=phone, customer_whatsapp=whatsapp,
        customer_email=(customer_email or "").strip().lower(), status=status,
        channel=Order.Channel.IMPORTED, created_by=user, created_at=created_at, notes=(notes or "").strip(),
    )
    handed_over = []
    for row in items:
        service = Service.objects.filter(pk=row["service_id"]).first()
        if service is None:
            raise ValidationError("Choose a service for every item.")
        quantity, collected = int(row["quantity"]), int(row.get("collected") or 0)
        if quantity < 1 or not 0 <= collected <= quantity:
            raise ValidationError(f"{service.name}: check the quantity and how many were already collected.")
        if row["unit_price"] < 0:
            raise ValidationError(f"{service.name}: the price can't be negative.")
        item = OrderItem.objects.create(order=order, service=service, quantity=quantity,
                                        unit_price=row["unit_price"], description=row.get("description", ""))
        if collected:
            handed_over.append((item, collected))
    if handed_over:
        collection = Collection.objects.create(order=order, handed_over_by=user, collected_at=created_at,
                                               collected_by_name="Before this system",
                                               note=f"From old record {old_reference}".strip())
        for item, qty in handed_over:
            CollectionLine.objects.create(collection=collection, order_item=item, quantity=qty)
    OrderStatusHistory.objects.create(order=order, from_status="", to_status=status, changed_by=user,
                                      note=f"Imported from old record {old_reference}".strip())
    record("order.import", actor=user, obj=order,
           details={"order_number": order.order_number, "old_reference": old_reference,
                    "handed_over_before": {str(i.pk): q for i, q in handed_over}}, request=request)
    return order
