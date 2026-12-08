"""Small helpers to create test data. Shared by all apps' tests."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.accounts.roles import OWNER, STAFF
from apps.catalog.models import Service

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


def make_service(name="Shirt", price="500.00", active=True):
    """Reuses a service with the same name (names are unique)."""
    service, _ = Service.objects.get_or_create(
        name=name, defaults={"current_price": Decimal(price), "is_active": active})
    return service


def make_order(staff, items=None, **kwargs):
    """A walk-in order. items: list of (service, quantity) pairs."""
    from apps.orders.services import create_order

    if items is None:
        items = [(make_service(), 2)]
    kwargs.setdefault("customer_name", "Ada Obi")
    kwargs.setdefault("customer_phone", "08031234567")
    return create_order(staff, items=[{"service_id": s.pk, "quantity": q} for s, q in items], **kwargs)
