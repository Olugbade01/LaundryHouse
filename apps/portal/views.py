"""
Customer portal and public order tracking.

Isolation rule: customers only ever see their own records. Every order read here goes
through Order.objects.for_customer(request.user), and receipts are filtered by the
order's customer, so other people's records return 404.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts import linking
from apps.accounts import services as accounts
from apps.accounts.models import GuestLinkRequest
from apps.accounts.roles import is_shop_staff
from apps.catalog.models import ItemType, Price, Service
from apps.core.ratelimit import client_ip, is_rate_limited
from apps.finance.models import Receipt
from apps.finance.services import receipt_amount
from apps.notifications import services as notifications
from apps.orders import services as order_services
from apps.orders.models import Dispute, Order

from . import forms

HOUR = 60 * 60
TRACK_LIMIT_PER_IP = 20
TRACK_LIMIT_PER_ORDER = 10  # stops guessing phone numbers for one order from many addresses
CLAIM_LIMIT_PER_USER = 10


def _too_many(request):
    return render(request, "too_many_requests.html", status=429)


def _order_page_context(order):
    """What a customer (or a guest with the right phone) may see about one order."""
    return {
        "order": order,
        "items": order.items.with_collected().select_related("item_type", "service"),
        "history": order.status_history.all(),
        "collections": order.collections.prefetch_related("lines__order_item__item_type", "lines__order_item__service"),
    }


# ---------- Public tracking ----------

def track(request):
    """Guest tracking: order number + the phone used for the order. Shows that one order only."""
    form = forms.TrackForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        number = form.cleaned_data["order_number"]
        if (is_rate_limited(f"track-ip:{client_ip(request)}", TRACK_LIMIT_PER_IP, HOUR)
                or is_rate_limited(f"track-order:{number}", TRACK_LIMIT_PER_ORDER, HOUR)):
            return _too_many(request)
        order = (Order.objects.with_balance()
                 .filter(order_number=number, customer_phone=form.cleaned_data["phone"]).first())
        if order is not None:
            # Rendered straight from the POST: no link to share, nothing stored in the session.
            return render(request, "portal/track_result.html", _order_page_context(order))
        form.add_error(None, "We couldn't find an order with that number and phone number. "
                             "Check your drop-off ticket.")
    return render(request, "portal/track.html", {"form": form})


# ---------- Customer area ----------

@login_required
def start(request):
    """Where people land after logging in."""
    if is_shop_staff(request.user):
        return redirect("dashboard:home")
    return redirect("portal:orders")


@login_required
def orders(request):
    return render(request, "portal/orders.html", {
        "orders": Order.objects.for_customer(request.user).with_balance().with_item_counts(),
        "found_count": linking.find_guest_orders(request.user).count(),
        "waiting_links": request.user.link_requests.filter(status=GuestLinkRequest.Status.AWAITING_STAFF)
                                                    .select_related("order"),
    })


@login_required
def order_detail(request, number):
    order = get_object_or_404(Order.objects.for_customer(request.user).with_balance(), order_number=number)
    context = _order_page_context(order)
    context["transactions"] = order.transactions.select_related("receipt", "reverses")
    context["disputes"] = order.disputes.select_related("raised_by") if order.status == Order.Status.COLLECTED else []
    context["dispute_form"] = forms.DisputeForm() if order.status == Order.Status.COLLECTED else None
    return render(request, "portal/order_detail.html", context)


@login_required
@require_POST
def raise_dispute(request, number):
    order = get_object_or_404(Order.objects.for_customer(request.user), order_number=number)
    if order.status != Order.Status.COLLECTED:
        messages.error(request, "Disputes can only be raised on completed orders.")
        return redirect("portal:order_detail", number=number)
    form = forms.DisputeForm(request.POST)
    if form.is_valid():
        from apps.notifications.models import Notification
        from apps.notifications.services import notify_staff
        dispute = Dispute.objects.create(
            order=order,
            raised_by=request.user,
            message=form.cleaned_data["message"],
        )
        notify_staff(Notification.Kind.DISPUTE, order, dispute=dispute)
        messages.success(request, "Your dispute has been submitted. We'll be in touch.")
    else:
        messages.error(request, "Please describe the problem before submitting.")
    return redirect("portal:order_detail", number=number)


@login_required
def receipt(request, receipt_number):
    """A payment receipt or refund slip, only for the customer's own orders."""
    receipt = get_object_or_404(
        Receipt.objects.select_related("transaction__order", "issued_by")
        .filter(transaction__order__in=Order.objects.for_customer(request.user)),
        receipt_number=receipt_number)
    return render(request, "portal/receipt.html", {
        "receipt": receipt, "order": receipt.transaction.order, "amount": receipt_amount(receipt)})


@login_required
def link_orders(request):
    """Add guest orders to the account: confirm email matches, or type a ticket number."""
    claim_form = forms.ClaimForm(request.POST or None)
    if request.method == "POST" and claim_form.is_valid():
        if is_rate_limited(f"claim-user:{request.user.pk}", CLAIM_LIMIT_PER_USER, HOUR):
            return _too_many(request)
        try:
            link = linking.claim_by_number(request.user, claim_form.cleaned_data["order_number"], request=request)
        except ValidationError as exc:
            claim_form.add_error("order_number", exc)
        else:
            _say_link_result(request, link)
            return redirect("portal:link_orders")
    return render(request, "portal/link_orders.html", {
        "found": linking.find_guest_orders(request.user).with_total(),
        "claim_form": claim_form,
        "has_phone": bool(request.user.phone),
    })


@login_required
@require_POST
def confirm_found(request, number):
    """The customer confirms one of the orders found with their verified email."""
    order = get_object_or_404(linking.find_guest_orders(request.user), order_number=number)
    try:
        link = linking.confirm_link(request.user, order, request=request)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        _say_link_result(request, link)
    return redirect("portal:link_orders")


def _say_link_result(request, link):
    if link.status == GuestLinkRequest.Status.LINKED:
        messages.success(request, f"Order {link.order.order_number} is now in your account.")
    else:
        messages.info(request, f"Thanks. Staff will check order {link.order.order_number} and add it "
                               "to your account. You may be asked to confirm it at the shop.")


@login_required
def my_details(request):
    user = request.user
    form = forms.DetailsForm(request.POST or None, initial={"full_name": user.full_name, "phone": user.phone})
    if request.method == "POST" and form.is_valid():
        accounts.update_my_details(user, request=request, **form.cleaned_data)
        messages.success(request, "Your details are saved.")
        return redirect("portal:my_details")
    return render(request, "portal/my_details.html", {"form": form})


@login_required
def notification_list(request):
    """The customer's own messages. Opening the page doesn't mark them read; the button does."""
    if request.method == "POST":
        notifications.mark_all_read(request.user)
        return redirect("portal:notifications")
    from apps.notifications.models import Notification
    return render(request, "portal/notifications.html", {
        "notes": request.user.notifications.exclude(
            kind=Notification.Kind.ONLINE_ORDER
        ).select_related("order")[:100],
    })


# ---------- Online order placement ----------

PLACE_ORDER_LIMIT_PER_USER = 20  # per hour


@login_required
def place_order(request):
    """A logged-in customer places an order. Staff are redirected to the dashboard."""
    if is_shop_staff(request.user):
        return redirect("dashboard:order_new")

    user = request.user
    if not user.phone:
        messages.warning(
            request,
            "Please add your phone number before placing an order. "
            "Staff need it to contact you about pickup."
        )
        return redirect("portal:my_details")

    form = forms.PlaceOrderForm(request.POST or None)
    item_formset = forms.OrderItemFormSet(request.POST or None, prefix="items")

    if request.method == "POST":
        if is_rate_limited(f"place-order-user:{user.pk}", PLACE_ORDER_LIMIT_PER_USER, HOUR):
            return _too_many(request)

        if form.is_valid() and item_formset.is_valid():
            data = form.cleaned_data
            # Collect valid, non-empty item rows.
            items = []
            for item_form in item_formset:
                if not item_form.cleaned_data:
                    continue
                price = item_form.cleaned_data.get("price")
                if price is None:
                    continue
                items.append({
                    "price_id": price.pk,
                    "quantity": item_form.cleaned_data["quantity"],
                    "description": item_form.cleaned_data.get("description", ""),
                })
            if not items:
                form.add_error(None, "Add at least one item.")
            else:
                try:
                    order = order_services.create_online_order(
                        user,
                        items=items,
                        delivery_type=data["delivery_type"],
                        delivery_address=data.get("delivery_address", ""),
                        notes=data.get("notes", ""),
                        request=request,
                    )
                except ValidationError as exc:
                    form.add_error(None, " ".join(exc.messages))
                else:
                    messages.success(
                        request,
                        f"Order {order.order_number} placed. "
                        "We'll be in touch to confirm the details."
                    )
                    return redirect("portal:order_detail", number=order.order_number)

    # Build price lookup for the JS: {item_type_id: [service_id, ...]} of available pairs.
    available_prices = (
        Price.objects.available()
        .values_list("item_type_id", "service_id")
    )
    available_map = {}
    for it_id, svc_id in available_prices:
        available_map.setdefault(it_id, []).append(svc_id)

    return render(request, "portal/place_order.html", {
        "form": form,
        "item_formset": item_formset,
        "item_types": ItemType.objects.filter(is_active=True).order_by("name"),
        "services": Service.objects.filter(is_active=True).order_by("display_order", "name"),
        "available_map": available_map,
    })


# ---------- Session management ----------

@login_required
@require_POST
def logout_all_sessions(request):
    """Sign the user out of every device by deleting all their sessions."""
    from django.contrib.auth import logout
    from django.contrib.sessions.models import Session
    from apps.audit.services import record

    user = request.user
    # Delete all sessions that belong to this user. We find them by decoding each one
    # (expensive but rare — users don't do this often).
    all_sessions = Session.objects.filter(expire_date__gt=timezone.now())
    for session in all_sessions:
        try:
            data = session.get_decoded()
        except Exception:
            continue
        if str(data.get("_auth_user_id")) == str(user.pk):
            session.delete()
    record("account.logout_all", actor=user, obj=user, request=request)
    logout(request)
    messages.success(request, "You have been signed out of all devices.")
    return redirect("login")
