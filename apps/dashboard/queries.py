"""Read-only questions the staff dashboard asks. Balances are always calculated, never stored."""

import re
from decimal import Decimal

from django.db.models import Count, Q, Sum

from apps.accounts.models import GuestLinkRequest
from apps.notifications.models import Notification
from apps.core.phones import normalize_phone
from apps.orders.models import Order

S = Order.Status


def live_orders():
    """Every order except cancelled ones (cancelled orders owe nothing and hold nothing)."""
    return Order.objects.exclude(status=S.CANCELLED)


def owing_orders():
    """Orders with money still owed, oldest first. Includes orders collected with owner approval."""
    return (live_orders().with_balance().with_item_counts().filter(balance__gt=0)
            .select_related("customer").order_by("created_at", "id"))


def undelivered_orders():
    """Orders with items still in the shop, oldest first."""
    return (live_orders().with_balance().with_item_counts().filter(items_undelivered__gt=0)
            .select_related("customer").order_by("created_at", "id"))


def balances_by_customer(orders):
    """
    Group owing orders by customer: by account if linked, otherwise by phone number
    (guests have no account, but their phone is always stored). Biggest debt first.
    """
    groups = {}
    for order in orders:
        key = ("account", order.customer_id) if order.customer_id else ("phone", order.customer_phone)
        group = groups.setdefault(key, {
            "name": order.customer.full_name if order.customer_id else order.customer_name,
            "email": order.customer.email if order.customer_id else "",
            "phone": order.customer_phone,
            "is_guest": not order.customer_id,
            "orders": [],
            "owed": Decimal("0.00"),
        })
        group["orders"].append(order)
        group["owed"] += order.balance
    return sorted(groups.values(), key=lambda g: (-g["owed"], g["name"]))


def overview():
    """Numbers for the dashboard home page."""
    money = owing_orders().aggregate(owed=Sum("balance"), count=Count("id"))
    items = undelivered_orders().aggregate(items=Sum("items_undelivered"), count=Count("id"))
    by_status = dict(Order.objects.order_by().values_list("status").annotate(n=Count("id")))
    return {
        "owed": money["owed"] or Decimal("0.00"),
        "owing_count": money["count"],
        "undelivered_items": items["items"] or 0,
        "undelivered_count": items["count"],
        "received": by_status.get(S.RECEIVED, 0),
        "processing": by_status.get(S.PROCESSING, 0),
        "ready": by_status.get(S.READY, 0),
        "links_waiting": GuestLinkRequest.objects.filter(status=GuestLinkRequest.Status.AWAITING_STAFF).count(),
    }


def search_orders(qs, text):
    """
    Match order number, customer name, email or phone. Phones can be typed any way:
    "0803 123 4567", "+2348031234567" or just part of the number.
    """
    text = (text or "").strip()
    if not text:
        return qs
    if text.upper().startswith("ALH"):
        return qs.filter(order_number__icontains=text)  # an order number, not a phone
    q = (Q(order_number__icontains=text) | Q(customer_name__icontains=text)
         | Q(customer_email__icontains=text) | Q(customer__email__icontains=text)
         | Q(customer__full_name__icontains=text) | Q(import_record__old_reference__icontains=text))
    try:
        q |= Q(customer_phone=normalize_phone(text))
    except ValueError:
        pass
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 4:
        # Part of a number. A leading 0 (local format) is dropped, as phones are stored as +234...
        q |= Q(customer_phone__contains=digits.lstrip("0") or digits)
    return qs.filter(q)


def ready_to_close():
    """Everything handed over and nothing owed, waiting for the owner to close. Oldest first."""
    return (Order.objects.exclude(status__in=[S.COLLECTED, S.CANCELLED]).with_balance().with_item_counts()
            .filter(items_in__gt=0, items_undelivered=0, balance=0).order_by("created_at", "id"))


def whatsapp_to_send():
    """Guest messages not yet sent on WhatsApp (guests get no email or in-app message)."""
    return (Notification.objects.filter(user__isnull=True, whatsapp_sent_at__isnull=True)
            .exclude(order__customer_whatsapp="").select_related("order").order_by("created_at", "id"))
