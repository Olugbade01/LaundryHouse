"""
Staff and owner screens. Views only read data and call service functions;
all rules and permission checks live in the services (apps/*/services.py).
"""

from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts import linking
from apps.accounts.models import GuestLinkRequest
from apps.accounts.roles import owner_required, staff_required
from apps.catalog import services as catalog
from apps.catalog.models import Service
from apps.finance import services as finance
from apps.finance.models import Receipt, Transaction
from apps.notifications.models import Notification
from apps.orders import services as orders
from apps.orders.models import Order, OrderItem

from . import forms, queries

PAGE_SIZE = 50


def _errors(exc):
    return " ".join(exc.messages)


def _get_order(number):
    return get_object_or_404(Order.objects.with_balance(), order_number=number)


# ---------- Orders ----------

@staff_required
def home(request):
    """Dashboard overview: money owed, items still here, orders waiting for action."""
    return render(request, "dashboard/home.html", {
        "stats": queries.overview(),
        "ready_waiting": queries.live_orders().filter(status=Order.Status.READY).with_balance()
                                .order_by("created_at", "id")[:10],
        "received_waiting": queries.live_orders().filter(status=Order.Status.RECEIVED).with_balance()
                                   .order_by("created_at", "id")[:10],
        "ready_to_close": queries.ready_to_close()[:20],
        "whatsapp_to_send": queries.whatsapp_to_send()[:20],
    })


@staff_required
def order_list(request):
    """All orders, newest first, with search and filters."""
    filter_form = forms.OrderFilterForm(request.GET or None)
    qs = Order.objects.with_balance().with_item_counts().select_related("customer")
    if filter_form.is_valid():
        data = filter_form.cleaned_data
        qs = queries.search_orders(qs, data["q"])
        if data["status"]:
            qs = qs.filter(status=data["status"])
        if data["date_from"]:
            qs = qs.filter(created_at__date__gte=data["date_from"])
        if data["date_to"]:
            qs = qs.filter(created_at__date__lte=data["date_to"])
        if data["owing"]:
            qs = qs.filter(balance__gt=0).exclude(status=Order.Status.CANCELLED)
        if data["undelivered"]:
            qs = qs.filter(items_undelivered__gt=0).exclude(status=Order.Status.CANCELLED)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    # Keep the search when moving between pages.
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "dashboard/order_list.html",
                  {"page": page, "filter_form": filter_form, "query_string": params.urlencode()})


@staff_required
def balances(request):
    """Outstanding balances per order and per customer, with the grand total."""
    owing = list(queries.owing_orders())
    return render(request, "dashboard/balances.html", {
        "orders": owing,
        "customers": queries.balances_by_customer(owing),
        "total": sum((o.balance for o in owing), Decimal("0.00")),
    })


@staff_required
def undelivered(request):
    """Orders with items still in the shop, oldest first."""
    orders_here = list(queries.undelivered_orders())
    return render(request, "dashboard/undelivered.html", {
        "orders": orders_here,
        "total_items": sum(o.items_undelivered for o in orders_here),
    })


@staff_required
def order_new(request):
    form = forms.NewOrderForm(request.POST or None)
    item_forms = forms.ItemFormSet(request.POST or None, prefix="items")
    if request.method == "POST" and form.is_valid() and item_forms.is_valid():
        items = [
            {"service_id": f.cleaned_data["service"].pk, "quantity": f.cleaned_data["quantity"],
             "description": f.cleaned_data["description"]}
            for f in item_forms if f.cleaned_data.get("service")
        ]
        data = form.cleaned_data
        try:
            order = orders.create_order(
                request.user, customer_name=data["customer_name"], customer_phone=data["customer_phone"],
                customer_email=data["customer_email"], customer_whatsapp=data["customer_whatsapp"],
                account=data["account_email"],
                branch=data.get("branch"), notes=data["notes"], items=items, request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, f"Order {order.order_number} created.")
            return redirect("dashboard:order_detail", number=order.order_number)
    return render(request, "dashboard/order_new.html", {"form": form, "item_forms": item_forms})


@staff_required
def order_detail(request, number):
    order = _get_order(number)
    next_statuses = orders.allowed_next_statuses(order)
    items = order.items.with_collected().select_related("service")
    return render(request, "dashboard/order_detail.html", {
        "order": order,
        "items": items,
        "items_remaining": sum(i.remaining for i in items),
        "collections": order.collections.select_related("handed_over_by", "approval__approved_by")
                                         .prefetch_related("lines__order_item__service"),
        "history": order.status_history.select_related("changed_by"),
        "can_edit_items": orders.can_edit_items(request.user, order),
        "add_item_form": forms.AddItemForm(),
        "next_statuses": [(s, Order.Status(s).label) for s in next_statuses],
        "can_cancel": request.user.has_perm("accounts.cancel_order") and order.status not in orders.CLOSED,
        "transactions": order.transactions.select_related("recorded_by", "receipt", "reverses"),
        "notifications": order.notifications.select_related("whatsapp_sent_by"),
        "close_problems": orders.close_problems(order),
        "can_close": request.user.has_perm("accounts.close_order"),
        "payment_form": forms.PaymentForm(initial={"amount": order.balance if order.balance > 0 else None}),
        "can_take_payment": order.balance > 0 and order.status != Order.Status.CANCELLED,
        "can_refund": request.user.has_perm("accounts.issue_refund") and order.net_paid > 0
                      and order.status != Order.Status.CANCELLED,
        "can_reverse": request.user.has_perm("accounts.reverse_transaction")
                       and order.status != Order.Status.CANCELLED,
    })


@staff_required
@require_POST
def item_add(request, number):
    order = _get_order(number)
    form = forms.AddItemForm(request.POST)
    if form.is_valid():
        try:
            orders.add_item(request.user, order, service_id=form.cleaned_data["service"].pk,
                            quantity=form.cleaned_data["quantity"],
                            description=form.cleaned_data["description"], request=request)
            messages.success(request, "Item added.")
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    else:
        messages.error(request, "Choose a service and a quantity.")
    return redirect("dashboard:order_detail", number=number)


@staff_required
def item_edit(request, number, item_id):
    order = _get_order(number)
    item = get_object_or_404(OrderItem, pk=item_id, order=order)
    form = forms.EditItemForm(request.POST or None,
                              initial={"quantity": item.quantity, "description": item.description})
    if request.method == "POST" and form.is_valid():
        try:
            orders.update_item(request.user, item, quantity=form.cleaned_data["quantity"],
                               description=form.cleaned_data["description"], request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Item updated.")
            return redirect("dashboard:order_detail", number=number)
    return render(request, "dashboard/item_edit.html", {"order": order, "item": item, "form": form})


@staff_required
@require_POST
def item_remove(request, number, item_id):
    order = _get_order(number)
    item = get_object_or_404(OrderItem, pk=item_id, order=order)
    try:
        orders.remove_item(request.user, item, request=request)
        messages.success(request, "Item removed.")
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    return redirect("dashboard:order_detail", number=number)


@staff_required
@require_POST
def status_change(request, number):
    order = _get_order(number)
    form = forms.StatusForm(request.POST)
    if form.is_valid():
        try:
            orders.change_status(request.user, order, form.cleaned_data["status"],
                                 note=form.cleaned_data["note"], request=request)
            messages.success(request, "Status updated.")
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    return redirect("dashboard:order_detail", number=number)


@owner_required
def order_cancel(request, number):
    order = _get_order(number)
    form = forms.CancelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            orders.cancel_order(request.user, order, form.cleaned_data["reason"], request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, f"Order {order.order_number} cancelled.")
            return redirect("dashboard:order_detail", number=number)
    return render(request, "dashboard/order_cancel.html", {"order": order, "form": form})


@staff_required
def order_ticket(request, number):
    """Printable drop-off ticket given to the customer."""
    order = _get_order(number)
    return render(request, "dashboard/order_ticket.html",
                  {"order": order, "items": order.items.select_related("service")})


@owner_required
@require_POST
def order_close(request, number):
    """Owner's approval that the order is complete. Nothing on it can change afterwards."""
    order = _get_order(number)
    form = forms.CloseOrderForm(request.POST)
    note = form.cleaned_data["note"] if form.is_valid() else ""
    try:
        orders.close_order(request.user, order, note=note, request=request)
        messages.success(request, f"Order {order.order_number} closed as Delivered/Collected.")
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    return redirect("dashboard:order_detail", number=number)


@staff_required
@require_POST
def whatsapp_sent(request, number, note_id):
    """Staff mark a message as sent on WhatsApp (they send it from the shop phone)."""
    from apps.notifications.services import mark_whatsapp_sent

    note = get_object_or_404(Notification, pk=note_id, order__order_number=number)
    mark_whatsapp_sent(request.user, note, request=request)
    messages.success(request, "Marked as sent on WhatsApp.")
    if request.POST.get("next") == "home":  # the button on the dashboard list
        return redirect("dashboard:home")
    return redirect("dashboard:order_detail", number=number)


# ---------- Collection ----------

@staff_required
def collect(request, number):
    order = _get_order(number)
    items = order.items.with_collected().select_related("service")
    form = forms.CollectForm(request.POST or None, items=items,
                             initial={"collected_by_name": order.customer_name})
    if request.method == "POST" and form.is_valid():
        try:
            orders.collect_items(request.user, order, quantities=form.quantities(),
                                 collected_by_name=form.cleaned_data["collected_by_name"],
                                 note=form.cleaned_data["note"], request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Hand-over recorded.")
            return redirect("dashboard:order_detail", number=number)
    return render(request, "dashboard/collect.html", {
        "order": order, "form": form, "approval": orders.usable_approval(order),
        "can_approve": request.user.has_perm("accounts.approve_collection_with_balance"),
    })


@owner_required
def collection_approve(request, number):
    order = _get_order(number)
    form = forms.ApprovalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            orders.approve_collection(request.user, order, form.cleaned_data["reason"], request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Approved. Staff can now hand over items once.")
            return redirect("dashboard:collect", number=number)
    return render(request, "dashboard/collection_approve.html", {"order": order, "form": form})


# ---------- Money ----------

@staff_required
@require_POST
def payment_add(request, number):
    order = _get_order(number)
    form = forms.PaymentForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter an amount and choose how it was paid.")
        return redirect("dashboard:order_detail", number=number)
    try:
        receipt = finance.record_payment(request.user, order, request=request, **form.cleaned_data)
    except ValidationError as exc:
        messages.error(request, _errors(exc))
        return redirect("dashboard:order_detail", number=number)
    messages.success(request, f"Payment recorded. Receipt {receipt.receipt_number}.")
    return redirect("dashboard:receipt", receipt_number=receipt.receipt_number)


@owner_required
def refund_add(request, number):
    order = _get_order(number)
    form = forms.RefundForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            slip = finance.issue_refund(request.user, order, request=request, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, f"Refund recorded. Refund slip {slip.receipt_number}.")
            return redirect("dashboard:receipt", receipt_number=slip.receipt_number)
    return render(request, "dashboard/refund_add.html", {"order": order, "form": form})


@owner_required
def transaction_reverse(request, number, txn_id):
    order = _get_order(number)
    txn = get_object_or_404(Transaction, pk=txn_id, order=order)
    form = forms.ReversalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            finance.reverse_transaction(request.user, txn, reason=form.cleaned_data["reason"], request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Transaction reversed.")
            return redirect("dashboard:order_detail", number=number)
    return render(request, "dashboard/transaction_reverse.html", {"order": order, "txn": txn, "form": form})


@staff_required
def receipt(request, receipt_number):
    """Printable payment receipt or refund slip."""
    receipt = get_object_or_404(
        Receipt.objects.select_related("transaction__order", "transaction__recorded_by", "issued_by"),
        receipt_number=receipt_number)
    return render(request, "dashboard/receipt.html",
                  {"receipt": receipt, "order": receipt.transaction.order,
                   "amount": finance.receipt_amount(receipt)})


# ---------- Services and prices ----------

@staff_required
def service_list(request):
    return render(request, "dashboard/service_list.html", {"services": Service.objects.all()})


@owner_required
def service_new(request):
    form = forms.ServiceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            catalog.create_service(request.user, name=form.cleaned_data["name"],
                                   category=form.cleaned_data["category"], price=form.cleaned_data["price"],
                                   request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Service added.")
            return redirect("dashboard:service_list")
    return render(request, "dashboard/service_new.html", {"form": form})


@owner_required
def service_edit(request, service_id):
    service = get_object_or_404(Service, pk=service_id)
    details_form = forms.ServiceDetailsForm(
        initial={"name": service.name, "category": service.category, "is_active": service.is_active})
    price_form = forms.PriceChangeForm(initial={"new_price": service.current_price})
    if request.method == "POST":
        try:
            if "change_price" in request.POST:
                price_form = forms.PriceChangeForm(request.POST)
                if price_form.is_valid():
                    catalog.change_price(request.user, service, price_form.cleaned_data["new_price"],
                                         price_form.cleaned_data["reason"], request=request)
                    messages.success(request, "Price changed.")
                    return redirect("dashboard:service_edit", service_id=service.pk)
            else:
                details_form = forms.ServiceDetailsForm(request.POST)
                if details_form.is_valid():
                    catalog.update_service_details(request.user, service, request=request,
                                                   **details_form.cleaned_data)
                    messages.success(request, "Service updated.")
                    return redirect("dashboard:service_edit", service_id=service.pk)
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    return render(request, "dashboard/service_edit.html", {
        "service": service, "details_form": details_form, "price_form": price_form,
        "price_history": service.price_changes.select_related("changed_by"),
    })


# ---------- Guest-order links ----------

@staff_required
def link_queue(request):
    """Phone-only guest-order matches waiting for staff, and recent decisions."""
    base = GuestLinkRequest.objects.select_related("user", "order", "reviewed_by")
    return render(request, "dashboard/link_queue.html", {
        "waiting": base.filter(status=GuestLinkRequest.Status.AWAITING_STAFF),
        "recent": base.exclude(status=GuestLinkRequest.Status.AWAITING_STAFF).order_by("-reviewed_at", "-id")[:20],
        "form": forms.LinkDecisionForm(),
    })


@staff_required
def link_decide(request, request_id):
    link = get_object_or_404(GuestLinkRequest.objects.select_related("user", "order"), pk=request_id)
    order = Order.objects.with_balance().get(pk=link.order_id)
    form = forms.LinkDecisionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            if data["decision"] == "approve":
                linking.approve_link(request.user, link, note=data["note"], request=request)
                messages.success(request, f"Order {order.order_number} linked to {link.user.email}.")
            else:
                linking.reject_link(request.user, link, data["note"], request=request)
                messages.success(request, f"Request for {order.order_number} rejected.")
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            return redirect("dashboard:link_queue")
    return render(request, "dashboard/link_decide.html", {"link": link, "order": order, "form": form})


# ---------- Website details ----------

@owner_required
def website_edit(request):
    """The owner fills in what the public website shows. Blank fields are hidden there."""
    from apps.website.forms import SiteProfileForm
    from apps.website.models import SiteProfile
    from apps.website.services import update_profile

    form = SiteProfileForm(request.POST or None, instance=SiteProfile.load())
    if request.method == "POST" and form.is_valid():
        update_profile(request.user, request=request, **form.cleaned_data)
        messages.success(request, "Website details saved.")
        return redirect("dashboard:website_edit")
    return render(request, "dashboard/website_edit.html", {"form": form})


# ---------- Diagnostics (owner) ----------

IP_HEADERS = ["REMOTE_ADDR", "HTTP_X_FORWARDED_FOR", "HTTP_CF_CONNECTING_IP", "HTTP_TRUE_CLIENT_IP", "HTTP_X_REAL_IP"]


@owner_required
def diagnostics(request):
    """
    After deploying: shows which address headers the host sends (to set CLIENT_IP_HEADER),
    and sends a test email to the owner (to check the email provider).
    """
    from django.conf import settings
    from django.core.mail import send_mail

    from apps.audit.services import record
    from apps.core.ratelimit import client_ip

    if request.method == "POST":
        try:
            send_mail(f"Test email from {settings.BUSINESS_NAME}",
                      "If you can read this, email sending works.", None, [request.user.email])
        except Exception as exc:  # show the provider's error to the owner
            messages.error(request, f"Sending failed: {exc}")
        else:
            record("diagnostics.test_email", request=request)
            messages.success(request, f"Test email sent to {request.user.email}. Check your inbox and spam folder.")
        return redirect("dashboard:diagnostics")
    return render(request, "dashboard/diagnostics.html", {
        "headers": [(h, request.META.get(h, "")) for h in IP_HEADERS],
        "client_ip": client_ip(request),
        "client_ip_header": settings.CLIENT_IP_HEADER or "(not set: using REMOTE_ADDR)",
        "is_secure": request.is_secure(),
        "debug": settings.DEBUG,
        "email_backend": settings.MAILERS["default"]["BACKEND"].rsplit(".", 2)[-2],
    })
