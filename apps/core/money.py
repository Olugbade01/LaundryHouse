"""Money helpers. Amounts are always Decimal in naira, never float."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import models

KOBO = Decimal("0.01")


def money_field(**kwargs):
    """Standard field for naira amounts (up to ₦9,999,999,999.99)."""
    return models.DecimalField(max_digits=12, decimal_places=2, **kwargs)


def to_money(value):
    """Convert to a Decimal rounded to kobo. Rejects floats to avoid rounding errors."""
    if isinstance(value, float):
        raise TypeError("Use Decimal or str for money, not float.")
    return Decimal(value).quantize(KOBO, rounding=ROUND_HALF_UP)


def format_naira(value):
    """Decimal('12500') -> '₦12,500.00'; negatives -> '-₦500.00'."""
    amount = to_money(value)
    sign = "-" if amount < 0 else ""
    return f"{sign}₦{abs(amount):,.2f}"
