"""Small helpers to create test data. Shared by all apps' tests."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.accounts.roles import OWNER, STAFF
from apps.catalog.models import ItemType, Price, Service

PASSWORD = "a-Strong-pass-123"


def make_user(email="customer@example.com", group=None, verified=True, name="Test Person"):
    user = get_user_model().objects.create_user(
        email, PASSWORD, full_name=name, email_verified_at=timezone.now() if verified else None)
    if group:
        user.groups.add(Group.objects.get(name=group))
    return user


def make_owner(email="owner@example.com"):
    return make_user(email, group=OWNER, name="Owner Person")


def make_staff(email="staff@example.com"):
    return make_user(email, group=STAFF, name="Staff Person")


def make_price(name="Shirt", price="500.00", active=True, service="Wash and iron"):
    """
    A price for the pair (item type `name`, `service`). Reuses the pair if it exists.
    `active=False` makes the price unavailable for new orders.
    """
    item_type, _ = ItemType.objects.get_or_create(name=name)
    service_obj, _ = Service.objects.get_or_create(name=service)
    row, _ = Price.objects.get_or_create(item_type=item_type, service=service_obj,
                                         defaults={"current_price": Decimal(price), "is_active": active})
    return row


def make_order(staff, items=None, **kwargs):
    """A walk-in order. items: list of (price, quantity) pairs."""
    from apps.orders.services import create_order

    if items is None:
        items = [(make_price(), 2)]
    kwargs.setdefault("customer_name", "Ada Obi")
    kwargs.setdefault("customer_phone", "08031234567")
    return create_order(staff, items=[{"price_id": p.pk, "quantity": q} for p, q in items], **kwargs)
