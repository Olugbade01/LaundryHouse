"""Read-only money questions about orders. Safe to import from anywhere."""

from decimal import Decimal

from django.db.models import Sum

from .models import Transaction


def net_paid(order):
    """Money in minus money out, counting reversals."""
    return Transaction.objects.filter(order=order).aggregate(s=Sum("amount"))["s"] or Decimal("0.00")


def has_any_payment(order):
    """True once any payment was ever recorded, even if it was later reversed."""
    return Transaction.objects.filter(order=order, kind=Transaction.Kind.PAYMENT).exists()


def order_money(order):
    """
    The money breakdown for one order: items_total, express_charge, discount_total,
    pickup_fee, delivery_fee, total, net_paid and balance.
    """
    from apps.orders.models import Order

    money = Order.objects.with_total().values(
        "items_total", "express_charge", "discount_total", "pickup_fee", "delivery_fee", "total").get(pk=order.pk)
    money["net_paid"] = net_paid(order)
    money["balance"] = money["total"] - money["net_paid"]
    return money
