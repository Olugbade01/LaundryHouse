"""
Customer notifications: order received, ready for collection, payment recorded,
order cancelled, refund issued. In-app and email for account holders. Guests get
no email: staff send their messages on WhatsApp from the shop phone (tap to send).

notify() is called by the order and money services inside their transaction. The
in-app row is saved with that change (and rolled back with it). The email is sent only
after the change is saved, so nobody is told about something that didn't happen. An
email failure never undoes the change; it is written on the notification instead.
"""

import logging
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import is_shop_staff
from apps.audit.services import record
from apps.core.money import format_naira
from apps.finance.queries import order_money

from .models import Notification

K = Notification.Kind
log = logging.getLogger(__name__)


def _message(kind, order, receipt=None, to_status=None, dispute=None):
    money = order_money(order)
    number = order.order_number
    owed = money["balance"]
    still_to_pay = f" Still to pay: {format_naira(owed)}." if owed > 0 else ""
    if kind == K.RECEIVED:
        items = sum(i.quantity for i in order.items.all())
        return (f"We've received your order {number} ({items} item{'s' if items != 1 else ''}). "
                f"Total: {format_naira(money['total'])}.{still_to_pay}")
    if kind == K.READY:
        return f"Your order {number} is ready for collection.{still_to_pay}"
    if kind == K.PAYMENT:
        amount = receipt.transaction.amount
        return (f"We received {format_naira(amount)} for order {number}. "
                f"Receipt {receipt.receipt_number}.{still_to_pay or ' Fully paid.'}")
    if kind == K.CANCELLED:
        return f"Your order {number} has been cancelled. Please contact us if you have any questions."
    if kind == K.REFUND:
        amount = -receipt.transaction.amount
        return f"We have refunded {format_naira(amount)} for order {number}. Refund slip {receipt.receipt_number}."
    if kind == K.ONLINE_ORDER:
        channel = "Pickup" if order.delivery_address else "Walk-in"
        return (f"New online order {number} from {order.customer_name} ({order.customer_phone}). "
                f"Channel: {channel}."
                + (f" Address: {order.delivery_address}. Call to agree the pickup fee." if order.delivery_address else ""))
    if kind == K.STATUS_CHANGE:
        label = to_status or order.get_status_display()
        return f"Order {number} status changed to {label} by {order.customer_name}."
    if kind == K.COLLECTED:
        return f"Your order {number} has been delivered/collected. Thank you for choosing us!"
    if kind == K.DISPUTE:
        msg = dispute.message[:80] + ("…" if len(dispute.message) > 80 else "")
        return f'Customer dispute on order {number} from {order.customer_name}: "{msg}"'
    raise ValueError(f"Unknown notification kind: {kind}")


def _email_address(order):
    """
    Account holders: their verified login email. Guests: no email (owner's decision,
    2026-12-08). Guest messages are still recorded, for WhatsApp later.
    """
    if order.customer_id and order.customer.email_verified_at:
        return order.customer.email
    return ""


def notify(kind, order, receipt=None):
    """Record a notification for the order's customer and email it once the change is saved."""
    if kind == K.ONLINE_ORDER:
        return _notify_staff_online_order(order)
    note = Notification.objects.create(
        user=order.customer, order=order, kind=kind,
        message=_message(kind, order, receipt), email_to=_email_address(order))
    if note.email_to:
        transaction.on_commit(lambda: send_email(note.pk))
    return note


def notify_staff(kind, order, *, to_status=None, dispute=None):
    """
    Create one Notification row per active staff/owner user for a staff-only alert.
    Used for status changes and disputes. Returns the list of created notifications.
    """
    from apps.accounts.models import User
    from apps.accounts.roles import OWNER, STAFF

    staff_users = User.objects.filter(
        groups__name__in=[OWNER, STAFF], is_active=True
    ).distinct()

    message = _message(kind, order, to_status=to_status, dispute=dispute)
    notes = []
    for staff in staff_users:
        note = Notification.objects.create(
            user=staff, order=order, kind=kind, message=message, email_to="",
        )
        notes.append(note)
    return notes


def _notify_staff_online_order(order):
    """
    Create one Notification row per active staff/owner user for a new online order.
    These are staff alerts — no email to the customer. The WhatsApp link on each
    notification row points to the customer's number so staff can call or message them.
    Returns the list of created notifications.
    """
    from apps.accounts.models import User
    from apps.accounts.roles import OWNER, STAFF

    staff_users = User.objects.filter(
        groups__name__in=[OWNER, STAFF], is_active=True
    ).distinct()

    message = _message(K.ONLINE_ORDER, order)
    notes = []
    for staff in staff_users:
        note = Notification.objects.create(
            user=staff, order=order, kind=K.ONLINE_ORDER, message=message,
            email_to="",  # staff alert — no email blast
        )
        notes.append(note)
    return notes


def send_email(notification_id):
    note = Notification.objects.select_related("order", "user").get(pk=notification_id)
    order = note.order
    if note.user_id:
        link = settings.SITE_URL + reverse("portal:order_detail", args=[order.order_number])
    else:
        link = settings.SITE_URL + reverse("portal:track")
    context = {"note": note, "order": order, "name": order.customer_name, "link": link,
               "business_name": settings.BUSINESS_NAME, "is_guest": not note.user_id}
    try:
        send_mail(
            subject=render_to_string("notifications/emails/subject.txt", context).strip(),
            message=render_to_string("notifications/emails/body.txt", context),
            from_email=None,
            recipient_list=[note.email_to],
        )
    except Exception as exc:  # the email provider is down, a bad address, etc.
        log.exception("Notification email %s failed", note.pk)
        # Store only the exception class and a short summary — not the full message,
        # which may contain SMTP credentials or API key fragments from the provider.
        note.email_error = (type(exc).__name__ + ": " + str(exc))[:300] or type(exc).__name__
        note.save(update_fields=["email_error"])
        return False
    note.emailed_at = timezone.now()
    note.email_error = ""
    note.save(update_fields=["emailed_at", "email_error"])
    return True


def unread_count(user):
    if not user.is_authenticated:
        return 0
    # Exclude staff-only alerts from the customer unread count.
    return Notification.objects.filter(
        user=user, read_at__isnull=True
    ).exclude(kind=K.ONLINE_ORDER).count()


def mark_all_read(user):
    Notification.objects.filter(user=user, read_at__isnull=True).update(read_at=timezone.now())


# ---------- WhatsApp (sent by staff from the shop phone) ----------

def whatsapp_text(note):
    """The message to paste into WhatsApp, with the tracking link for guests."""
    text = f"Hello {note.order.customer_name}, {note.message}"
    if note.user_id is None:
        text += f" Track your order: {settings.SITE_URL}{reverse('portal:track')}"
    return f"{text}\n{settings.BUSINESS_NAME}"


def whatsapp_link(note):
    """Opens WhatsApp with the message ready; staff press send. Empty if there is no number."""
    digits = "".join(c for c in note.order.customer_whatsapp if c.isdigit())
    if not digits:
        return ""
    return f"https://wa.me/{digits}?text={quote(whatsapp_text(note))}"


def mark_whatsapp_sent(user, note, request=None):
    if not is_shop_staff(user):
        raise PermissionDenied("Only shop staff can do this.")
    if note.whatsapp_sent_at is None:
        note.whatsapp_sent_at = timezone.now()
        note.whatsapp_sent_by = user
        note.save(update_fields=["whatsapp_sent_at", "whatsapp_sent_by"])
        record("notification.whatsapp_sent", actor=user, obj=note.order,
               details={"notification": note.pk, "kind": note.kind}, request=request)
    return note
