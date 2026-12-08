from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import DecimalField, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core.append_only import AppendOnlyModel
from apps.core.money import money_field

MONEY = DecimalField(max_digits=12, decimal_places=2)


class OrderQuerySet(models.QuerySet):
    def with_total(self):
        """Adds `total` = sum of quantity x unit price. Calculated, never stored."""
        line_totals = (
            OrderItem.objects.filter(order=OuterRef("pk"))
            .values("order")
            .annotate(t=Sum(F("quantity") * F("unit_price"), output_field=MONEY))
            .values("t")
        )
        # A subquery (not a join) so later sums, e.g. payments, don't double count.
        return self.annotate(total=Coalesce(Subquery(line_totals, output_field=MONEY), Value(Decimal("0.00"))))

    def with_balance(self):
        """Adds `total`, `net_paid` and `balance` (= total - net paid). Calculated, never stored."""
        from apps.finance.models import Transaction

        paid = (Transaction.objects.filter(order=OuterRef("pk")).values("order")
                .annotate(s=Sum("amount")).values("s"))
        return self.with_total().annotate(
            net_paid=Coalesce(Subquery(paid, output_field=MONEY), Value(Decimal("0.00")))
        ).annotate(balance=F("total") - F("net_paid"))


class Order(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready for collection"
        COLLECTED = "collected", "Delivered/Collected"
        CANCELLED = "cancelled", "Cancelled"

    class Channel(models.TextChoices):
        WALK_IN = "walk_in", "Walk-in"
        ONLINE = "online", "Online"

    order_number = models.CharField(max_length=20, unique=True, editable=False)
    # Empty for guest orders. Name and phone below are ALWAYS stored, guest or not.
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="orders")
    customer_name = models.CharField(max_length=150)
    customer_phone = models.CharField(max_length=20, help_text="Stored as +234...")
    customer_email = models.EmailField(blank=True)
    # Change only through orders.services.change_status(), which writes the history.
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECEIVED)
    channel = models.CharField(max_length=20, choices=Channel.choices, default=Channel.WALK_IN)
    branch = models.ForeignKey("core.Branch", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="orders")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["customer_phone"]),
            models.Index(fields=["status"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self):
        return self.order_number

    @property
    def is_guest(self):
        return self.customer_id is None

    def get_total(self):
        """Total for one order (lists should use Order.objects.with_total())."""
        result = self.items.aggregate(t=Sum(F("quantity") * F("unit_price"), output_field=MONEY))["t"]
        return result or Decimal("0.00")


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="items")
    service = models.ForeignKey("catalog.Service", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=200, blank=True, help_text="e.g. colour, brand, stains")
    quantity = models.PositiveIntegerField()
    # Copied from the catalog by the server when the item is added. Never from a form.
    unit_price = money_field()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name="item_quantity_at_least_one"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="item_price_not_negative"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.service}"

    @property
    def line_total(self):
        return self.quantity * self.unit_price


class OrderStatusHistory(AppendOnlyModel):
    """Every status change, with who and when. Never changed or deleted."""

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="status_history")
    from_status = models.CharField(max_length=20, choices=Order.Status.choices, blank=True)  # blank = new order
    to_status = models.CharField(max_length=20, choices=Order.Status.choices)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["changed_at", "id"]
        verbose_name_plural = "order status history"

    def __str__(self):
        return f"{self.order}: {self.from_status or 'new'} -> {self.to_status}"
