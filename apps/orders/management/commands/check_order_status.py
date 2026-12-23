"""
Management command: check_order_status

Iterates every order and compares order.status to the to_status of its latest
OrderStatusHistory entry. Prints any mismatches and exits non-zero if any are found.

Usage:
    python manage.py check_order_status
"""

from django.core.management.base import BaseCommand

from apps.orders.models import Order, OrderStatusHistory


class Command(BaseCommand):
    help = "Check that every order's status matches its latest history entry."

    def handle(self, *args, **options):
        mismatches = []

        for order in Order.objects.all():
            last = (
                OrderStatusHistory.objects.filter(order=order)
                .order_by("changed_at", "id")
                .last()
            )
            if last is None:
                self.stdout.write(
                    self.style.WARNING(
                        f"Order {order.order_number}: no history entries."
                    )
                )
                mismatches.append(order.order_number)
                continue

            if order.status != last.to_status:
                self.stdout.write(
                    self.style.ERROR(
                        f"Order {order.order_number}: order.status={order.status!r} "
                        f"but latest history entry has to_status={last.to_status!r}."
                    )
                )
                mismatches.append(order.order_number)

        if mismatches:
            count = len(mismatches)
            self.stderr.write(
                self.style.ERROR(
                    f"\n{count} mismatch{'es' if count != 1 else ''} found."
                )
            )
            raise SystemExit(1)
        else:
            self.stdout.write(self.style.SUCCESS("All order statuses are consistent."))
