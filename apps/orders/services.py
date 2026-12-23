"""
All changes to orders go through these functions, never directly from views.
Each one checks permissions, locks the order row, and writes history/audit rows.
Permission problems raise PermissionDenied; broken business rules raise ValidationError.
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.roles import is_owner, is_shop_staff
from apps.audit.services import record
from apps.catalog.models import Price, ShopSettings
from apps.core.money import format_naira, to_money
from apps.core.numbers import ORDER, format_order_number, next_number
from apps.core.phones import normalize_phone
from apps.finance.queries import has_any_payment, net_paid
from apps.notifications.models import Notification
from apps.notifications.services import notify, notify_staff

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

# Forward order for determining backward moves: earlier index = earlier in the flow.
_STATUS_ORDER = [S.RECEIVED, S.PROCESSING, S.READY]


class StaleStatusError(ValidationError):
    """
    Raised when the order's current status doesn't match what the caller expected.
    Carries enough information to build a conflict confirmation UI.
    """

    def __init__(self, *, current_status, current_status_display, entry, requested_to_status):
        self.current_status = current_status
        self.current_status_display = current_status_display
        self.changed_by = entry.changed_by if entry else None
        self.changed_at = entry.changed_at if entry else None
        self.changer_role = entry.role if entry else ""
        self.requested_to_status = requested_to_status
        super().__init__(
            f"The order status has changed to {current_status_display!r} since you loaded the page. "
            "Please review the conflict and confirm your action."
        )


def order_has_payment(order):
    """True once any payment has ever been recorded (even if later reversed)."""
    return has_any_payment(order)


def _check_totals(order):
    """
    After any change to items, charges or discount: the discount can't be more than the
    items (+ express), and the total may not drop below what has been paid.
    """
    money = Order.objects.with_total().values("items_total", "express_charge", "discount_total", "total") \
                                      .get(pk=order.pk)
    if money["discount_total"] > money["items_total"] + money["express_charge"]:
        raise ValidationError("The discount would be more than the cost of the items. "
                              "Lower or remove the discount first.")
    if money["total"] < net_paid(order):
        raise ValidationError("The new total would be less than what has been paid. "
                              "Give a refund first, then make this change.")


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
    role = ""
    if user is None:
        role = OrderStatusHistory.Role.SYSTEM
    elif is_owner(user):
        role = OrderStatusHistory.Role.OWNER
    elif is_shop_staff(user):
        role = OrderStatusHistory.Role.STAFF
    OrderStatusHistory.objects.create(
        order=order,
        from_status=from_status,
        to_status=to_status,
        changed_by=user,
        note=note,
        role=role,
        role_backfilled=False,
    )


def allowed_next_statuses(order, user=None):
    """
    Returns the list of statuses this user can manually set from the current order status.
    Staff: only the transitions defined in MANUAL_TRANSITIONS.
    Owner: any non-terminal, non-current status (they can jump further back, but need a reason).
    """
    if user is not None and is_owner(user):
        return [s for s in _STATUS_ORDER if s != order.status]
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


def _add_item(order, price_id, quantity, description=""):
    # The price comes from the price list, read fresh from the database, never from the form.
    price = Price.objects.available().select_related("item_type", "service").filter(pk=price_id).first()
    if price is None:
        raise ValidationError("That item and service is not available.")
    if int(quantity) < 1:
        raise ValidationError("Quantity must be at least 1.")
    return OrderItem.objects.create(order=order, item_type=price.item_type, service=price.service,
                                    quantity=int(quantity), description=(description or "").strip(),
                                    unit_price=price.current_price)


def _fee(value, label):
    try:
        value = to_money(value or 0)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError(f"Enter a valid {label}.") from exc
    if value < 0:
        raise ValidationError(f"The {label} can't be negative.")
    return value


def _shop_express_percent():
    percent = ShopSettings.load().express_percent
    if percent <= 0:
        raise ValidationError("Express service has no charge set yet. The owner sets it on the Prices page.")
    return percent


@transaction.atomic
def create_order(user, *, customer_name, customer_phone, items, customer_email="", account=None,
                 branch=None, notes="", customer_whatsapp="", pickup_fee=0, delivery_fee=0, express=False,
                 request=None):
    """
    Staff create a walk-in order. `account` links it to a customer account; leave it empty
    for a guest order. `items` is a list of dicts: price_id, quantity, description.
    `customer_whatsapp` defaults to the phone number. Pickup and delivery fees are typed by
    staff; the express percentage comes from the shop settings.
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
    pickup_fee, delivery_fee = _fee(pickup_fee, "pickup charge"), _fee(delivery_fee, "delivery charge")
    express_percent = _shop_express_percent() if express else Decimal("0.00")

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
        pickup_fee=pickup_fee,
        delivery_fee=delivery_fee,
        express_percent=express_percent,
    )
    for item in items:
        _add_item(order, item["price_id"], item["quantity"], item.get("description", ""))
    OrderStatusHistory.objects.create(order=order, from_status="", to_status=S.RECEIVED, changed_by=user,
                                      note="Order created",
                                      role=OrderStatusHistory.Role.OWNER if is_owner(user) else OrderStatusHistory.Role.STAFF,
                                      role_backfilled=False)
    record("order.create", actor=user, obj=order,
           details={"order_number": order.order_number, "guest": account is None,
                    "pickup_fee": str(pickup_fee), "delivery_fee": str(delivery_fee),
                    "express_percent": str(express_percent)}, request=request)
    notify(Notification.Kind.RECEIVED, order)
    return order


@transaction.atomic
def add_item(user, order, *, price_id, quantity, description="", request=None):
    order = _lock(order)
    _ensure_can_edit_items(user, order)
    item = _add_item(order, price_id, quantity, description)
    record("order.item_add", actor=user, obj=order,
           details={"item": item.pk, "name": item.name, "quantity": item.quantity,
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
    _check_totals(order)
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
    details = {"item": item.pk, "name": item.name, "quantity": item.quantity,
               "unit_price": str(item.unit_price)}
    item.delete()
    _check_totals(order)
    record("order.item_remove", actor=user, obj=order, details=details, request=request)


@transaction.atomic
def change_status(user, order, to_status, *, expected_status, note="", reason="", request=None):
    """
    Manual status change. `expected_status` is the status the caller saw on screen.
    Raises StaleStatusError if the order has been updated since the page was loaded.
    Staff: transitions from MANUAL_TRANSITIONS only; no reason required.
    Owner: any non-terminal status; backward moves require a reason.
    """
    _require_staff(user)
    order = _lock(order)

    # Stale-read check: must happen after the row lock.
    if order.status != expected_status:
        entry = order.status_history.last()
        raise StaleStatusError(
            current_status=order.status,
            current_status_display=S(order.status).label,
            entry=entry,
            requested_to_status=to_status,
        )

    if is_owner(user):
        # Owners can move to any non-terminal status.
        if order.status in CLOSED:
            raise ValidationError(
                f"This order is already {order.get_status_display().lower()}. Nothing can be changed."
            )
        if to_status in CLOSED or to_status == order.status:
            raise ValidationError(
                f"Can't change to {S(to_status).label} here."
            )
        if to_status not in _STATUS_ORDER:
            raise ValidationError(f"Unknown status: {to_status!r}.")
        # Backward move requires a reason.
        current_index = _STATUS_ORDER.index(order.status) if order.status in _STATUS_ORDER else -1
        to_index = _STATUS_ORDER.index(to_status) if to_status in _STATUS_ORDER else -1
        is_backward = to_index < current_index
        if is_backward and not (reason or "").strip():
            raise ValidationError("Give a reason for moving the order backward.")
    else:
        # Staff: only the allowed manual transitions.
        if to_status not in allowed_next_statuses(order):
            raise ValidationError(
                f"Can't change from {order.get_status_display()} to {S(to_status).label} here."
            )

    combined_note = " | ".join(filter(None, [(reason or "").strip(), (note or "").strip()]))
    from_status = order.status
    _set_status(order, to_status, user, combined_note)
    record("order.status", actor=user, obj=order, details={"from": from_status, "to": to_status},
           request=request)
    if to_status == S.READY:
        notify(Notification.Kind.READY, order)
    notify_staff(Notification.Kind.STATUS_CHANGE, order, to_status=S(to_status).label)
    return order


# ---------- Charges and discount ----------

def _ensure_open(order):
    if order.status in CLOSED:
        raise ValidationError(f"This order is {order.get_status_display().lower()}. Nothing on it can be changed.")


@transaction.atomic
def set_fees(user, order, *, pickup_fee, delivery_fee, request=None):
    """Staff set the pickup and delivery charges (separate amounts, 0 = none)."""
    _require_staff(user)
    order = _lock(order)
    _ensure_open(order)
    pickup_fee, delivery_fee = _fee(pickup_fee, "pickup charge"), _fee(delivery_fee, "delivery charge")
    before = {"pickup_fee": str(order.pickup_fee), "delivery_fee": str(order.delivery_fee)}
    order.pickup_fee, order.delivery_fee = pickup_fee, delivery_fee
    order.save(update_fields=["pickup_fee", "delivery_fee"])
    _check_totals(order)
    after = {"pickup_fee": str(pickup_fee), "delivery_fee": str(delivery_fee)}
    if before != after:
        record("order.fees", actor=user, obj=order, details={"before": before, "after": after}, request=request)
    return order


@transaction.atomic
def set_express(user, order, express, request=None):
    """
    Mark an order express (the shop's current express % is copied onto it) or not.
    It changes the price, so it follows the item rule: staff until a payment exists, then the owner.
    """
    order = _lock(order)
    _ensure_can_edit_items(user, order)
    old = order.express_percent
    if bool(express) == (old > 0):
        return order  # no change (an express order keeps the percentage it was marked with)
    new = _shop_express_percent() if express else Decimal("0.00")
    order.express_percent = new
    order.save(update_fields=["express_percent"])
    _check_totals(order)
    record("order.express", actor=user, obj=order, details={"old": str(old), "new": str(new)}, request=request)
    return order


@transaction.atomic
def set_discount(user, order, *, amount=0, percent=0, reason="", request=None):
    """
    Owner only. A discount is either a naira amount or a percentage of items + express (not
    both; 0 and 0 removes it). A reason is always needed. Allowed after payments have started,
    but the total can't drop below what has been paid (refund first).
    """
    if not user.has_perm("accounts.give_discount"):
        raise PermissionDenied("Only the owner can give discounts.")
    order = _lock(order)
    _ensure_open(order)
    amount = _fee(amount, "discount amount")
    try:
        percent = Decimal(str(percent or 0)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError("Enter a valid percentage.") from exc
    if amount and percent:
        raise ValidationError("Give the discount as an amount or as a percentage, not both.")
    if not Decimal("0") <= percent <= Decimal("100"):
        raise ValidationError("A percentage discount must be between 0% and 100%.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for the discount (or for removing it).")
    before = {"amount": str(order.discount_amount), "percent": str(order.discount_percent)}
    order.discount_amount, order.discount_percent = amount, percent
    order.discount_reason = reason if (amount or percent) else ""
    order.save(update_fields=["discount_amount", "discount_percent", "discount_reason"])
    _check_totals(order)
    record("order.discount", actor=user, obj=order,
           details={"before": before, "after": {"amount": str(amount), "percent": str(percent)},
                    "reason": reason}, request=request)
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
    If this hand-over clears all remaining items and nothing is owed, the order is
    automatically marked Delivered/Collected and locked.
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
            raise ValidationError(f"{item.name}: you can hand over at most {item.remaining}.")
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

    # Auto-close if this hand-over cleared the last items and nothing is owed.
    remaining = sum(i.remaining for i in order.items.with_collected())
    if remaining == 0 and _balance(order) == 0:
        from_status = order.status
        _set_status(order, S.COLLECTED, user, "Automatically closed after final hand-over.")
        record("order.close", actor=user, obj=order,
               details={"from": from_status, "note": "auto"}, request=request)
        notify(Notification.Kind.COLLECTED, order)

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
    notify(Notification.Kind.COLLECTED, order)
    return order


# ---------- Online orders (placed by customers from the portal) ----------

@transaction.atomic
def create_online_order(user, *, items, delivery_type, delivery_address="", notes="", request=None):
    """
    A logged-in customer places an order from the portal.

    delivery_type: 'walk_in' or 'pickup'.
    delivery_address: required when delivery_type == 'pickup'. Staff call the customer
        to agree the pickup fee (₦1,000/km), then enter it via set_fees().
    items: list of dicts with price_id, quantity, description.

    The order is created with channel=ONLINE and created_by=the customer.
    Staff receive an in-app notification with a WhatsApp alert link.
    """
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("You must be logged in to place an order.")
    if is_shop_staff(user):
        raise PermissionDenied("Staff place orders from the dashboard, not the portal.")
    if delivery_type not in (Order.Channel.WALK_IN, "pickup"):
        raise ValidationError("Choose walk-in or pickup.")
    is_pickup = delivery_type == "pickup"
    if is_pickup and not (delivery_address or "").strip():
        raise ValidationError("Enter your address so we know where to collect from.")
    if not items:
        raise ValidationError("Add at least one item.")

    order = Order.objects.create(
        order_number=format_order_number(next_number(ORDER)),
        customer=user,
        customer_name=user.full_name,
        customer_phone=user.phone or "",
        customer_whatsapp=user.phone or "",
        customer_email=user.email,
        channel=Order.Channel.ONLINE,
        created_by=user,
        notes=(notes or "").strip(),
        delivery_address=(delivery_address or "").strip() if is_pickup else "",
    )
    for item in items:
        _add_item(order, item["price_id"], item["quantity"], item.get("description", ""))
    OrderStatusHistory.objects.create(order=order, from_status="", to_status=S.RECEIVED,
                                      changed_by=user, note="Online order placed by customer",
                                      role=OrderStatusHistory.Role.CUSTOMER,
                                      role_backfilled=False)
    record("order.create_online", actor=user, obj=order,
           details={"order_number": order.order_number, "delivery_type": delivery_type,
                    "has_address": bool(order.delivery_address)}, request=request)
    notify(Notification.Kind.RECEIVED, order)
    notify(Notification.Kind.ONLINE_ORDER, order)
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
    `items`: dicts with price_id, quantity, unit_price, description, collected.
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
        price = Price.objects.select_related("item_type", "service").filter(pk=row["price_id"]).first()
        if price is None:
            raise ValidationError("Choose an item and service for every line.")
        quantity, collected = int(row["quantity"]), int(row.get("collected") or 0)
        if quantity < 1 or not 0 <= collected <= quantity:
            raise ValidationError(f"{price}: check the quantity and how many were already collected.")
        if row["unit_price"] < 0:
            raise ValidationError(f"{price}: the price can't be negative.")
        item = OrderItem.objects.create(order=order, item_type=price.item_type, service=price.service,
                                        quantity=quantity,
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
                                      note=f"Imported from old record {old_reference}".strip(),
                                      role=OrderStatusHistory.Role.OWNER,
                                      role_backfilled=False)
    record("order.import", actor=user, obj=order,
           details={"order_number": order.order_number, "old_reference": old_reference,
                    "handed_over_before": {str(i.pk): q for i, q in handed_over}}, request=request)
    return order
