"""
Staff and owner screens. Views only read data and call service functions;
all rules and permission checks live in the services (apps/*/services.py).
"""

import json
from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts import linking
from apps.accounts.models import GuestLinkRequest
from apps.accounts.roles import is_owner, owner_required, staff_required
from apps.catalog import services as catalog
from apps.catalog.models import ItemType, Price, Service, ShopSettings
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
        "storage_due": queries.storage_due(),
        "pickup_pending_fee": queries.online_pickup_pending_fee()[:20],
        "recent_registrations": queries.recent_registrations(limit=5) if request.user.has_perm("accounts.manage_staff") else [],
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
    charges_form = forms.NewOrderChargesForm(request.POST or None, prefix="charges")
    if request.method == "POST" and all([form.is_valid(), item_forms.is_valid(), charges_form.is_valid()]):
        items = [
            {"price_id": f.cleaned_data["price"], "quantity": f.cleaned_data["quantity"],
             "description": f.cleaned_data["description"]}
            for f in item_forms if f.cleaned_data.get("price")
        ]
        data, charges = form.cleaned_data, charges_form.cleaned_data
        try:
            order = orders.create_order(
                request.user, customer_name=data["customer_name"], customer_phone=data["customer_phone"],
                customer_email=data["customer_email"], customer_whatsapp=data["customer_whatsapp"],
                account=data["account_email"],
                branch=data.get("branch"), notes=data["notes"], items=items,
                pickup_fee=charges["pickup_fee"], delivery_fee=charges["delivery_fee"],
                express=charges.get("express", False), request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, f"Order {order.order_number} created.")
            return redirect("dashboard:order_detail", number=order.order_number)
    return render(request, "dashboard/order_new.html",
                  {"form": form, "item_forms": item_forms, "charges_form": charges_form})


@staff_required
def order_detail(request, number):
    order = _get_order(number)
    next_statuses = orders.allowed_next_statuses(order, request.user)
    items = order.items.with_collected().select_related("item_type", "service")
    is_open = order.status not in orders.CLOSED
    can_edit_items = orders.can_edit_items(request.user, order)
    return render(request, "dashboard/order_detail.html", {
        "order": order,
        "is_owner": is_owner(request.user),
        "items": items,
        "items_remaining": sum(i.remaining for i in items),
        "collections": order.collections.select_related("handed_over_by", "approval__approved_by")
                                         .prefetch_related("lines__order_item__item_type",
                                                           "lines__order_item__service"),
        "history": order.status_history.select_related("changed_by"),
        "last_history": order.status_history.select_related("changed_by").last(),
        "can_edit_items": can_edit_items,
        "add_item_form": forms.AddItemForm(),
        "fees_form": forms.FeesForm(prefix="fees", initial={"pickup_fee": order.pickup_fee,
                                                             "delivery_fee": order.delivery_fee}),
        "can_set_fees": is_open,
        "shop_express_percent": ShopSettings.load().express_percent,
        "can_set_express": can_edit_items,
        "can_discount": is_open and request.user.has_perm("accounts.give_discount"),
        "storage": queries.storage_info(order),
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
        "disputes": order.disputes.select_related("raised_by"),
    })


@staff_required
@require_POST
def item_add(request, number):
    order = _get_order(number)
    form = forms.AddItemForm(request.POST)
    if form.is_valid():
        try:
            orders.add_item(request.user, order, price_id=form.cleaned_data["price"],
                            quantity=form.cleaned_data["quantity"],
                            description=form.cleaned_data["description"], request=request)
            messages.success(request, "Item added.")
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    else:
        messages.error(request, "Choose an item and service, and a quantity.")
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
            orders.change_status(
                request.user, order,
                form.cleaned_data["status"],
                expected_status=form.cleaned_data["expected_status"],
                note=form.cleaned_data["note"],
                reason=form.cleaned_data.get("reason", ""),
                request=request,
            )
            messages.success(request, "Status updated.")
        except orders.StaleStatusError as exc:
            # Store conflict info in session and redirect to the conflict page.
            changed_by_name = exc.changed_by.full_name if exc.changed_by else "System"
            request.session["status_conflict"] = {
                "order_number": order.order_number,
                "to_status": form.cleaned_data["status"],
                "expected_status": exc.current_status,
                "changed_by_name": changed_by_name,
                "changed_by_role": exc.changer_role,
                "changed_at": exc.changed_at.isoformat() if exc.changed_at else None,
                "note": form.cleaned_data["note"],
                "reason": form.cleaned_data.get("reason", ""),
            }
            return redirect("dashboard:status_conflict", number=order.order_number)
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    return redirect("dashboard:order_detail", number=number)


@staff_required
def status_conflict(request, number):
    """Show a conflict confirmation page when the order status changed since the page loaded."""
    conflict = request.session.get("status_conflict")
    if not conflict or conflict.get("order_number") != number:
        return redirect("dashboard:order_detail", number=number)

    order = _get_order(number)

    if request.method == "POST":
        form = forms.StatusConflictForm(request.POST)
        if form.is_valid():
            try:
                orders.change_status(
                    request.user, order,
                    form.cleaned_data["to_status"],
                    expected_status=form.cleaned_data["expected_status"],
                    note=form.cleaned_data["note"],
                    reason=form.cleaned_data.get("reason", ""),
                    request=request,
                )
                # Clear the session conflict key on success.
                request.session.pop("status_conflict", None)
                messages.success(request, "Status updated.")
                return redirect("dashboard:order_detail", number=number)
            except orders.StaleStatusError as exc:
                # Another race: update conflict data and re-show the page.
                changed_by_name = exc.changed_by.full_name if exc.changed_by else "System"
                request.session["status_conflict"] = {
                    "order_number": order.order_number,
                    "to_status": form.cleaned_data["to_status"],
                    "expected_status": exc.current_status,
                    "changed_by_name": changed_by_name,
                    "changed_by_role": exc.changer_role,
                    "changed_at": exc.changed_at.isoformat() if exc.changed_at else None,
                    "note": form.cleaned_data["note"],
                    "reason": form.cleaned_data.get("reason", ""),
                }
                # Reload the page with the new conflict data.
                conflict = request.session["status_conflict"]
                # Fall through to render below.
            except ValidationError as exc:
                messages.error(request, _errors(exc))
                return redirect("dashboard:order_detail", number=number)

    # Build the form pre-filled with the current expected_status.
    from django.utils.dateparse import parse_datetime
    changed_at = None
    if conflict.get("changed_at"):
        changed_at = parse_datetime(conflict["changed_at"])

    to_status = conflict["to_status"]
    to_status_label = Order.Status(to_status).label if to_status in Order.Status.values else to_status

    form = forms.StatusConflictForm(initial={
        "expected_status": conflict["expected_status"],
        "to_status": to_status,
        "note": conflict.get("note", ""),
        "reason": conflict.get("reason", ""),
    })

    return render(request, "dashboard/status_conflict.html", {
        "order": order,
        "conflict": conflict,
        "to_status_label": to_status_label,
        "changed_at": changed_at,
        "form": form,
    })


@staff_required
@require_POST
def fees_set(request, number):
    order = _get_order(number)
    form = forms.FeesForm(request.POST, prefix="fees")
    if form.is_valid():
        try:
            orders.set_fees(request.user, order, request=request, **form.cleaned_data)
            messages.success(request, "Pickup and delivery charges saved.")
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    else:
        messages.error(request, "Enter the charges as amounts (0 or more).")
    return redirect("dashboard:order_detail", number=number)


@staff_required
@require_POST
def express_set(request, number):
    order = _get_order(number)
    express = request.POST.get("express") == "on"
    try:
        orders.set_express(request.user, order, express, request=request)
        messages.success(request, "Marked as express." if express else "Express removed.")
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    return redirect("dashboard:order_detail", number=number)


@owner_required
def discount_set(request, number):
    order = _get_order(number)
    initial = {"kind": forms.DiscountForm.PERCENT if order.discount_percent else forms.DiscountForm.AMOUNT,
               "value": order.discount_percent or order.discount_amount or None}
    form = forms.DiscountForm(request.POST or None, initial=initial)
    remove_form = forms.RemoveDiscountForm(request.POST or None, prefix="remove")
    if request.method == "POST":
        removing = "remove" in request.POST
        chosen = remove_form if removing else form
        if chosen.is_valid():
            kwargs = ({"amount": 0, "percent": 0, "reason": remove_form.cleaned_data["reason"]} if removing
                      else form.service_kwargs())
            try:
                orders.set_discount(request.user, order, request=request, **kwargs)
            except ValidationError as exc:
                chosen.add_error(None, _errors(exc))
            else:
                messages.success(request, "Discount removed." if removing else "Discount saved.")
                return redirect("dashboard:order_detail", number=number)
        # Only show errors on the form that was sent.
        if removing:
            form = forms.DiscountForm(initial=initial)
        else:
            remove_form = forms.RemoveDiscountForm(prefix="remove")
    return render(request, "dashboard/discount.html", {
        "order": order, "form": form, "remove_form": remove_form,
        "service_charge": order.items_total + order.express_charge,
    })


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
                  {"order": order, "items": order.items.select_related("item_type", "service")})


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
    items = order.items.with_collected().select_related("item_type", "service")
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


# ---------- Price list: item types, services and a price for each pair ----------

@staff_required
def service_list(request):
    """The price list grouped by item type. Staff can look; only the owner gets the forms."""
    prices = Price.objects.select_related("item_type", "service")
    # Build a dict: {(item_type_id, service_id): Price}
    price_map = {}
    for price in prices:
        price_map[(price.item_type_id, price.service_id)] = price

    item_types = list(ItemType.objects.all())
    services = list(Service.objects.all())

    # Build grid rows: list of (item_type, [(service, price_or_None), ...])
    # Also track missing count
    grid_rows = []
    for it in item_types:
        row_cells = []
        has_missing = False
        for svc in services:
            p = price_map.get((it.pk, svc.pk))
            if p is None:
                has_missing = True
            row_cells.append((svc, p))
        grid_rows.append((it, row_cells, has_missing))

    services_json = json.dumps([{"pk": s.pk, "name": s.name} for s in services])

    return render(request, "dashboard/service_list.html", {
        "grid_rows": grid_rows,
        "item_types": item_types,
        "services": services,
        "express_percent": ShopSettings.load().express_percent,
        "price_form": forms.PriceAddForm(),
        "item_type_form": forms.NameForm(prefix="item_type"),
        "service_form": forms.NameForm(prefix="service"),
        "express_form": forms.ExpressForm(initial={"express_percent": ShopSettings.load().express_percent}),
        "services_json": services_json,
    })


def _post_and_back(request, form, action, success):
    """Shared by the small owner forms on the price list page."""
    if form.is_valid():
        try:
            action(form.cleaned_data)
            messages.success(request, success)
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect("dashboard:service_list")


@owner_required
@require_POST
def item_type_add(request):
    return _post_and_back(request, forms.NameForm(request.POST, prefix="item_type"),
                          lambda d: catalog.create_item_type(request.user, name=d["name"], request=request),
                          "Item type added.")


@owner_required
@require_POST
def service_add(request):
    return _post_and_back(request, forms.NameForm(request.POST, prefix="service"),
                          lambda d: catalog.create_service(request.user, name=d["name"], request=request),
                          "Service added.")


@owner_required
@require_POST
def price_add(request):
    return _post_and_back(
        request, forms.PriceAddForm(request.POST),
        lambda d: catalog.set_price(request.user, item_type=d["item_type"], service=d["service"],
                                    price=d["price"], request=request),
        "Price added.")


@owner_required
@require_POST
def express_percent_set(request):
    return _post_and_back(
        request, forms.ExpressForm(request.POST),
        lambda d: catalog.set_express_percent(request.user, d["express_percent"], request=request),
        "Express charge saved.")


def _name_edit(request, obj, update, kind):
    form = forms.NameEditForm(request.POST or None, initial={"name": obj.name, "is_active": obj.is_active})
    if request.method == "POST" and form.is_valid():
        try:
            update(request.user, obj, request=request, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, f"{kind} saved.")
            return redirect("dashboard:service_list")
    return render(request, "dashboard/name_edit.html", {"obj": obj, "kind": kind, "form": form})


@owner_required
def item_type_edit(request, item_type_id):
    return _name_edit(request, get_object_or_404(ItemType, pk=item_type_id), catalog.update_item_type, "Item type")


@owner_required
def service_edit(request, service_id):
    obj = get_object_or_404(Service, pk=service_id)
    form = forms.NameEditForm(request.POST or None,
                              initial={"name": obj.name, "is_active": obj.is_active,
                                       "display_order": obj.display_order})
    if request.method == "POST" and form.is_valid():
        try:
            catalog.update_service(request.user, obj, request=request,
                                   name=form.cleaned_data["name"],
                                   is_active=form.cleaned_data["is_active"])
            if form.cleaned_data.get("display_order") is not None:
                catalog.set_service_display_order(request.user, obj,
                                                  form.cleaned_data["display_order"],
                                                  request=request)
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Service saved.")
            return redirect("dashboard:service_list")
    return render(request, "dashboard/name_edit.html", {"obj": obj, "kind": "Service", "form": form})


@owner_required
@require_POST
def price_bulk_preview(request):
    """Parse a JSON batch of price changes and show a review screen. No DB writes."""
    try:
        changes_raw = json.loads(request.POST.get("changes", "[]"))
    except (json.JSONDecodeError, ValueError):
        messages.error(request, "Invalid price data.")
        return redirect("dashboard:service_list")

    reason = request.POST.get("reason", "").strip()
    preview = []
    reason_required = False
    for ch in changes_raw:
        try:
            it = ItemType.objects.get(pk=ch["item_type_id"])
            svc = Service.objects.get(pk=ch["service_id"])
        except (ItemType.DoesNotExist, Service.DoesNotExist, KeyError):
            continue
        existing = Price.objects.filter(item_type=it, service=svc).first()
        is_update = existing is not None
        if is_update:
            reason_required = True
        preview.append({
            "item_type_name": it.name,
            "service_name": svc.name,
            "old_price": existing.current_price if existing else None,
            "new_price": ch.get("new_price"),
            "is_update": is_update,
            "item_type_id": it.pk,
            "service_id": svc.pk,
        })

    return render(request, "dashboard/price_bulk_preview.html", {
        "preview": preview,
        "changes_json": request.POST.get("changes", "[]"),
        "reason": reason,
        "reason_required": reason_required,
    })


@owner_required
@require_POST
def price_bulk_save(request):
    """Apply a JSON batch of price changes from the preview form."""
    try:
        changes = json.loads(request.POST.get("changes", "[]"))
    except (json.JSONDecodeError, ValueError):
        messages.error(request, "Invalid price data.")
        return redirect("dashboard:service_list")

    reason = request.POST.get("reason", "").strip()
    try:
        results = catalog.bulk_set_prices(request.user, changes, reason=reason, request=request)
    except ValidationError as exc:
        messages.error(request, _errors(exc))
        return redirect("dashboard:service_list")

    messages.success(request, f"{len(results)} price{'s' if len(results) != 1 else ''} saved.")
    return redirect("dashboard:service_list")


@owner_required
def price_history(request, price_id):
    """Fragment showing full price history for one (item type, service) pair."""
    price = get_object_or_404(Price.objects.select_related("item_type", "service"), pk=price_id)
    history = price.price_changes.select_related("changed_by").order_by("-changed_at")
    return render(request, "dashboard/price_history.html", {"price": price, "history": history})


@owner_required
def price_edit(request, price_id):
    price = get_object_or_404(Price.objects.select_related("item_type", "service"), pk=price_id)
    form = forms.PriceChangeForm(initial={"new_price": price.current_price})
    if request.method == "POST":
        try:
            if "offered" in request.POST:
                catalog.set_price_active(request.user, price, request.POST["offered"] == "1", request=request)
                messages.success(request, "Saved.")
                return redirect("dashboard:price_edit", price_id=price.pk)
            form = forms.PriceChangeForm(request.POST)
            if form.is_valid():
                catalog.set_price(request.user, item_type=price.item_type, service=price.service,
                                  price=form.cleaned_data["new_price"], reason=form.cleaned_data["reason"],
                                  request=request)
                messages.success(request, "Price changed.")
                return redirect("dashboard:price_edit", price_id=price.pk)
        except ValidationError as exc:
            messages.error(request, _errors(exc))
    return render(request, "dashboard/price_edit.html", {
        "price": price, "form": form, "price_history": price.price_changes.select_related("changed_by"),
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


@owner_required
def registrations(request):
    """Owner only. All customer accounts, newest first, with active/inactive status."""
    from apps.dashboard.queries import recent_registrations
    customers = recent_registrations(limit=200)
    return render(request, "dashboard/registrations.html", {"customers": customers})


# ---------- Owner: staff management ----------

@owner_required
def staff_list(request):
    """All staff accounts: active and inactive."""
    from apps.accounts.models import User
    from apps.accounts.roles import STAFF, OWNER

    staff = (
        User.objects
        .filter(groups__name__in=[STAFF, OWNER])
        .exclude(pk=request.user.pk)
        .prefetch_related("groups")
        .order_by("full_name")
    )
    return render(request, "dashboard/staff_list.html", {"staff": staff})


@owner_required
def staff_new(request):
    """Owner creates a new staff account. A setup/reset email is sent automatically."""
    from apps.accounts.owner_services import create_staff

    form = forms.CreateStaffForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            staff = create_staff(
                request.user,
                full_name=form.cleaned_data["full_name"],
                email=form.cleaned_data["email"],
                phone=form.cleaned_data["phone"],
                request=request,
            )
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(
                request,
                f"Staff account created for {staff.full_name}. "
                f"A password setup link has been sent to {staff.email}.",
            )
            return redirect("dashboard:staff_list")
    return render(request, "dashboard/staff_new.html", {"form": form})


@owner_required
@require_POST
def staff_reset(request, user_id):
    """Owner sends a password reset link to a staff member."""
    from django.contrib.auth import get_user_model
    from apps.accounts.owner_services import send_staff_reset

    staff = get_object_or_404(get_user_model(), pk=user_id)
    try:
        send_staff_reset(request.user, staff, request=request)
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    else:
        messages.success(request, f"Password reset link sent to {staff.email}.")
    return redirect("dashboard:staff_list")


@owner_required
@require_POST
def staff_deactivate(request, user_id):
    """Owner deactivates a staff account."""
    from django.contrib.auth import get_user_model
    from apps.accounts.owner_services import deactivate_staff

    staff = get_object_or_404(get_user_model(), pk=user_id)
    try:
        deactivate_staff(request.user, staff, request=request)
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    else:
        messages.success(request, f"{staff.full_name}'s account has been deactivated.")
    return redirect("dashboard:staff_list")


@owner_required
@require_POST
def staff_reactivate(request, user_id):
    """Owner re-enables a deactivated staff account."""
    from django.contrib.auth import get_user_model
    from apps.accounts.owner_services import reactivate_staff

    staff = get_object_or_404(get_user_model(), pk=user_id)
    try:
        reactivate_staff(request.user, staff, request=request)
    except ValidationError as exc:
        messages.error(request, _errors(exc))
    else:
        messages.success(request, f"{staff.full_name}'s account has been reactivated.")
    return redirect("dashboard:staff_list")


# ---------- Owner: edit transaction reference / reason ----------

@owner_required
def transaction_edit(request, number, txn_id):
    """
    Owner only. Corrects the reference or reason on a payment or refund.
    Blocked on closed (Collected / Cancelled) orders, reversed transactions,
    and reversal entries themselves.
    """
    order = _get_order(number)
    txn = get_object_or_404(Transaction, pk=txn_id, order=order)
    form = forms.EditTransactionForm(
        request.POST or None,
        initial={"reference": txn.reference, "reason": txn.reason},
    )
    if request.method == "POST" and form.is_valid():
        try:
            finance.edit_transaction_note(
                request.user, txn,
                reference=form.cleaned_data["reference"],
                reason=form.cleaned_data["reason"],
                request=request,
            )
        except ValidationError as exc:
            form.add_error(None, _errors(exc))
        else:
            messages.success(request, "Transaction updated.")
            return redirect("dashboard:order_detail", number=number)
    return render(request, "dashboard/transaction_edit.html",
                  {"order": order, "txn": txn, "form": form})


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
