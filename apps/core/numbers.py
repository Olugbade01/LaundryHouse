"""
Gap-free document numbers.

The counter row is locked (SELECT ... FOR UPDATE) while a number is taken, so two
staff saving at the same moment can never get the same number. The number must be
taken inside the same database transaction that saves the document: if saving fails,
the counter rolls back too, so no number is skipped.
"""

from django.db import connection

from .models import Counter

ORDER = "order"
RECEIPT = "receipt"  # shared by payment receipts and refund slips


def next_number(counter_name):
    """Take the next number from a counter. Must be called inside transaction.atomic()."""
    if not connection.in_atomic_block:
        raise RuntimeError("next_number() must run inside transaction.atomic() to stay gap-free.")
    counter = Counter.objects.select_for_update().get(name=counter_name)
    value = counter.next_value
    counter.next_value = value + 1
    counter.save(update_fields=["next_value"])
    return value


def format_order_number(value):
    return f"ALH-{value:06d}"


def format_receipt_number(value):
    return f"ALH-R-{value:06d}"
