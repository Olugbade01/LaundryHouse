"""All changes to services and prices go through these functions."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.audit.services import record
from apps.core.money import to_money

from .models import PriceChange, Service


def _require_price_permission(user):
    if not user.has_perm("accounts.change_price"):
        raise PermissionDenied("Only the owner can set prices.")


def _check_price(price):
    price = to_money(price)
    if price < 0:
        raise ValidationError("A price cannot be negative.")
    return price


@transaction.atomic
def create_service(user, *, name, price, category="", request=None):
    """Owner only: setting a new service's price counts as setting a price."""
    _require_price_permission(user)
    price = _check_price(price)
    service = Service.objects.create(name=name.strip(), category=category.strip(), current_price=price)
    PriceChange.objects.create(service=service, old_price=None, new_price=price, changed_by=user,
                               reason="New service")
    record("service.create", actor=user, obj=service, details={"name": service.name, "price": str(price)},
           request=request)
    return service


@transaction.atomic
def change_price(user, service, new_price, reason, request=None):
    """Owner only. Orders already taken keep the price they were taken at."""
    _require_price_permission(user)
    new_price = _check_price(new_price)
    if not (reason or "").strip():
        raise ValidationError("Give a reason for the price change.")
    service = Service.objects.select_for_update().get(pk=service.pk)
    old_price = service.current_price
    if new_price == old_price:
        raise ValidationError("The new price is the same as the current price.")
    service.current_price = new_price
    service.save(update_fields=["current_price"])
    PriceChange.objects.create(service=service, old_price=old_price, new_price=new_price,
                               changed_by=user, reason=reason.strip())
    record("service.change_price", actor=user, obj=service,
           details={"old": str(old_price), "new": str(new_price), "reason": reason.strip()}, request=request)
    return service


@transaction.atomic
def update_service_details(user, service, *, name, category, is_active, request=None):
    """Name, category and active flag. Owner only (prices are changed with change_price)."""
    _require_price_permission(user)
    before = {"name": service.name, "category": service.category, "is_active": service.is_active}
    service.name, service.category, service.is_active = name.strip(), category.strip(), is_active
    service.save(update_fields=["name", "category", "is_active"])
    after = {"name": service.name, "category": service.category, "is_active": service.is_active}
    if before != after:
        record("service.update", actor=user, obj=service, details={"before": before, "after": after},
               request=request)
    return service
