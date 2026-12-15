"""
Storage rule (owner, 2026-12-12): finished orders are kept for up to 3 months, counted from
the day the order was finished (marked Ready for collection). After that a fresh service at
the full charge is needed. Staff are warned one week before the due date.
"""

import calendar
from datetime import timedelta

from django.db.models import Max, OuterRef, Subquery
from django.utils import timezone

STORAGE_MONTHS = 3
WARNING_DAYS = 7


def add_months(when, months):
    """Same day N months later; the 31st becomes the last day of a shorter month."""
    month_index = when.month - 1 + months
    year, month = when.year + month_index // 12, month_index % 12 + 1
    day = min(when.day, calendar.monthrange(year, month)[1])
    return when.replace(year=year, month=month, day=day)


def with_ready_at(qs):
    """Adds `ready_at`: the last time each order was marked Ready for collection."""
    from .models import Order, OrderStatusHistory

    last_ready = (OrderStatusHistory.objects.filter(order=OuterRef("pk"), to_status=Order.Status.READY)
                  .values("order").annotate(t=Max("changed_at")).values("t"))
    return qs.annotate(ready_at=Subquery(last_ready))


def storage_status(ready_at, now=None):
    """{'ready_at', 'due_at', 'days_left', 'overdue', 'warn'} for an order finished at `ready_at`."""
    now = now or timezone.now()
    due_at = add_months(timezone.localtime(ready_at), STORAGE_MONTHS)
    days_left = (due_at.date() - timezone.localtime(now).date()).days
    return {
        "ready_at": ready_at,
        "due_at": due_at,
        "days_left": days_left,
        "overdue": now >= due_at,
        "warn": due_at - now <= timedelta(days=WARNING_DAYS),
    }
