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
from django.views.decorators.http import require_POST

from apps.accounts import linking
from apps.accounts import services as accounts
from apps.accounts.models import GuestLinkRequest
from apps.accounts.roles import is_shop_staff
from apps.core.ratelimit import client_ip, is_rate_limited
from apps.finance.models import Receipt
from apps.finance.services import receipt_amount
from apps.notifications import services as notifications
from apps.orders.models import Order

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
    return render(request, "portal/order_detail.html", context)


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
    return render(request, "portal/notifications.html", {
        "notes": request.user.notifications.select_related("order")[:100],
    })
