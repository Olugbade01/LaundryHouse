"""All changes to item types, services, prices and shop pricing settings go through these functions."""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.audit.services import record
from apps.core.money import to_money

from .models import ItemType, Price, PriceChange, Service, ShopSettings


def _require_price_permission(user):
    if not user.has_perm("accounts.change_price"):
        raise PermissionDenied("Only the owner can change the price list.")


def _check_price(price):
    try:
        price = to_money(price)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("Enter a valid price.") from exc
    if price < 0:
        raise ValidationError("A price cannot be negative.")
    return price


def _clean_name(name, model, exclude=None):
    name = (name or "").strip()
    if not name:
        raise ValidationError("Enter a name.")
    taken = model.objects.filter(name__iexact=name)
    if exclude is not None:
        taken = taken.exclude(pk=exclude.pk)
    if taken.exists():
        raise ValidationError(f"“{name}” is already on the list.")
    return name


# ---------- The two lists ----------

def _create_named(model, action, user, name, request):
    _require_price_permission(user)
    obj = model.objects.create(name=_clean_name(name, model))
    record(action, actor=user, obj=obj, details={"name": obj.name}, request=request)
    return obj


def _update_named(obj, action, user, name, is_active, request):
    _require_price_permission(user)
    before = {"name": obj.name, "is_active": obj.is_active}
    obj.name, obj.is_active = _clean_name(name, type(obj), exclude=obj), bool(is_active)
    obj.save(update_fields=["name", "is_active"])
    after = {"name": obj.name, "is_active": obj.is_active}
    if before != after:
        record(action, actor=user, obj=obj, details={"before": before, "after": after}, request=request)
    return obj


@transaction.atomic
def create_item_type(user, *, name, request=None):
    """Owner only, e.g. "Shirt"."""
    return _create_named(ItemType, "item_type.create", user, name, request)


@transaction.atomic
def update_item_type(user, item_type, *, name, is_active, request=None):
    return _update_named(item_type, "item_type.update", user, name, is_active, request)


@transaction.atomic
def create_service(user, *, name, request=None):
    """Owner only, e.g. "Dry cleaning". New services go to the end of the display order."""
    _require_price_permission(user)
    name = _clean_name(name, Service)
    max_order = Service.objects.aggregate(m=models.Max("display_order"))["m"] or 0
    obj = Service.objects.create(name=name, display_order=max_order + 1)
    record("service.create", actor=user, obj=obj, details={"name": obj.name}, request=request)
    return obj


@transaction.atomic
def update_service(user, service, *, name, is_active, request=None):
    return _update_named(service, "service.update", user, name, is_active, request)


@transaction.atomic
def set_service_display_order(user, service, display_order, request=None):
    """Owner only. Set the display position of a service on the public website."""
    _require_price_permission(user)
    service = Service.objects.select_for_update().get(pk=service.pk)
    old = service.display_order
    service.display_order = int(display_order)
    service.save(update_fields=["display_order"])
    record("service.display_order", actor=user, obj=service,
           details={"old": old, "new": service.display_order}, request=request)
    return service


# ---------- Prices for each pair ----------

@transaction.atomic
def set_price(user, *, item_type, service, price, reason="", request=None):
    """
    Owner only. Sets the price of one (item type, service) pair. The first price for a
    pair needs no reason; changing it does. Orders already taken keep the price they were taken at.
    """
    _require_price_permission(user)
    new_price = _check_price(price)
    reason = (reason or "").strip()
    row = Price.objects.select_for_update().filter(item_type=item_type, service=service).first()
    if row is None:
        row = Price.objects.create(item_type=item_type, service=service, current_price=new_price)
        PriceChange.objects.create(price=row, old_price=None, new_price=new_price, changed_by=user,
                                   reason=reason or "New price")
        record("price.create", actor=user, obj=row,
               details={"item_type": item_type.name, "service": service.name, "price": str(new_price)},
               request=request)
        return row
    if not reason:
        raise ValidationError("Give a reason for the price change.")
    old_price = row.current_price
    if new_price == old_price:
        raise ValidationError("The new price is the same as the current price.")
    row.current_price = new_price
    row.save(update_fields=["current_price"])
    PriceChange.objects.create(price=row, old_price=old_price, new_price=new_price, changed_by=user,
                               reason=reason)
    record("price.change", actor=user, obj=row,
           details={"item_type": item_type.name, "service": service.name, "old": str(old_price),
                    "new": str(new_price), "reason": reason}, request=request)
    from apps.audit.alerts import alert_owner
    alert_owner(
        subject="Price changed",
        body=(
            f"A price was changed by {user.full_name}.\n\n"
            f"Service: {service.name}\n"
            f"Item type: {item_type.name}\n"
            f"Old price: {old_price}\n"
            f"New price: {new_price}\n"
            f"Reason: {reason or '(none given)'}\n\n"
            "Check the price list if this was unexpected."
        ),
    )
    return row


@transaction.atomic
def set_price_active(user, price, is_active, request=None):
    """Owner only. Stop (or start again) offering one pair. Its price history is kept."""
    _require_price_permission(user)
    price = Price.objects.select_for_update().get(pk=price.pk)
    if price.is_active != bool(is_active):
        price.is_active = bool(is_active)
        price.save(update_fields=["is_active"])
        record("price.offered" if is_active else "price.withdrawn", actor=user, obj=price,
               details={"pair": str(price)}, request=request)
    return price


# ---------- Shop-wide pricing settings ----------

@transaction.atomic
def bulk_set_prices(user, changes, reason="", request=None):
    """
    Owner only. Apply a batch of price changes from the grid.
    `changes` is a list of dicts: {item_type_id, service_id, new_price}.
    `reason` is required when at least one change updates an existing price.
    Returns a list of (Price, old_price_or_None) tuples for the review/audit trail.
    """
    _require_price_permission(user)
    reason = (reason or "").strip()

    # Validate every price first so we fail fast before touching the DB.
    parsed_changes = []
    for change in changes:
        raw_price = change.get("new_price")
        try:
            price_val = to_money(raw_price)
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValidationError("Enter a valid price.") from exc
        if price_val < 0:
            raise ValidationError("A price cannot be negative.")
        if price_val > Decimal("999999.99"):
            raise ValidationError(f"Price {price_val} is too large (maximum ₦999,999.99).")
        parsed_changes.append((change["item_type_id"], change["service_id"], price_val))

    # Check whether reason is required (any change updates an existing price).
    if not reason:
        for it_id, svc_id, _ in parsed_changes:
            if Price.objects.filter(item_type_id=it_id, service_id=svc_id).exists():
                raise ValidationError("Give a reason for the price change.")

    results = []
    for it_id, svc_id, price_val in parsed_changes:
        item_type = ItemType.objects.get(pk=it_id)
        service = Service.objects.get(pk=svc_id)
        existing = Price.objects.filter(item_type=item_type, service=service).first()
        old_price = existing.current_price if existing else None
        row = set_price(user, item_type=item_type, service=service,
                        price=price_val, reason=reason, request=request)
        results.append((row, old_price))
    return results


@transaction.atomic
def set_express_percent(user, percent, request=None):
    """Owner only. Orders already marked express keep the percentage they were marked with."""
    _require_price_permission(user)
    try:
        percent = Decimal(str(percent)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError("Enter a valid percentage.") from exc
    if not Decimal("0") <= percent <= Decimal("500"):
        raise ValidationError("The express charge must be between 0% and 500%.")
    settings_row = ShopSettings.objects.select_for_update().get(pk=ShopSettings.load().pk)
    old = settings_row.express_percent
    if old != percent:
        settings_row.express_percent, settings_row.updated_at = percent, timezone.now()
        settings_row.save(update_fields=["express_percent", "updated_at"])
        record("shop.express_percent", actor=user, obj=settings_row,
               details={"old": str(old), "new": str(percent)}, request=request)
    return settings_row
