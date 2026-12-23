from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.utils import timezone

from apps.core.append_only import AppendOnlyModel
from apps.core.money import money_field

MONEY = DecimalField(max_digits=12, decimal_places=2)


class OrderQuerySet(models.QuerySet):
    def for_customer(self, user):
        """The ONLY way the customer portal reads orders: just this customer's own."""
        if not user.is_authenticated:
            return self.none()
        return self.filter(customer=user)

    def with_total(self):
        """
        Adds the money breakdown and `total`. Calculated, never stored:

            items_total     = sum of quantity x unit price
            discount_total  = discount amount, or items_total x discount %
            express_charge  = (items_total - discount_total) x express % (rounded to nearest naira)
            total           = items_total - discount_total + express_charge + pickup_fee + delivery_fee
        """
        line_totals = (
            OrderItem.objects.filter(order=OuterRef("pk"))
            .values("order")
            .annotate(t=Sum(F("quantity") * F("unit_price"), output_field=MONEY))
            .values("t")
        )
        hundred = Value(Decimal("100"), output_field=MONEY)
        # A subquery (not a join) so later sums, e.g. payments, don't double count.
        qs = self.annotate(
            items_total=Coalesce(Subquery(line_totals, output_field=MONEY), Value(Decimal("0.00")),
                                 output_field=MONEY))
        qs = qs.annotate(discount_total=F("discount_amount") + Round(
            F("items_total") * F("discount_percent") / hundred, 2, output_field=MONEY))
        qs = qs.annotate(express_charge=Round(
            (F("items_total") - F("discount_total")) * F("express_percent") / hundred, 0,
            output_field=MONEY))
        return qs.annotate(total=F("items_total") - F("discount_total") + F("express_charge")
                           + F("pickup_fee") + F("delivery_fee"))

    def with_balance(self):
        """Adds `total`, `net_paid` and `balance` (= total - net paid). Calculated, never stored."""
        from apps.finance.models import Transaction

        paid = (Transaction.objects.filter(order=OuterRef("pk")).values("order")
                .annotate(s=Sum("amount")).values("s"))
        return self.with_total().annotate(
            net_paid=Coalesce(Subquery(paid, output_field=MONEY), Value(Decimal("0.00")))
        ).annotate(balance=F("total") - F("net_paid"))

    def with_item_counts(self):
        """Adds `items_in` (brought in), `items_collected` and `items_undelivered`."""
        brought = (OrderItem.objects.filter(order=OuterRef("pk")).values("order")
                   .annotate(s=Sum("quantity")).values("s"))
        taken = (CollectionLine.objects.filter(collection__order=OuterRef("pk")).values("collection__order")
                 .annotate(s=Sum("quantity")).values("s"))
        count = models.IntegerField()
        return self.annotate(
            items_in=Coalesce(Subquery(brought, output_field=count), Value(0)),
            items_collected=Coalesce(Subquery(taken, output_field=count), Value(0)),
        ).annotate(items_undelivered=F("items_in") - F("items_collected"))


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
        IMPORTED = "imported", "Imported from an old record"

    order_number = models.CharField(max_length=20, unique=True, editable=False)
    # Empty for guest orders. Name and phone below are ALWAYS stored, guest or not.
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="orders")
    customer_name = models.CharField(max_length=150)
    customer_phone = models.CharField(max_length=20, help_text="Stored as +234...")
    customer_email = models.EmailField(blank=True)
    # For WhatsApp messages sent by staff. Defaults to the phone number. Stored as +234...
    customer_whatsapp = models.CharField(max_length=20, blank=True)
    # Change only through orders.services.change_status(), which writes the history.
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECEIVED)
    channel = models.CharField(max_length=20, choices=Channel.choices, default=Channel.WALK_IN)
    branch = models.ForeignKey("core.Branch", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="orders")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)
    # Set for pickup orders placed online. Empty for walk-in. Staff call the customer to agree
    # the pickup fee (₦1,000/km) and then enter it via set_fees().
    delivery_address = models.TextField(blank=True,
                                        help_text="Customer's address for pickup orders. Empty for walk-in.")

    # Charges and discount. Each is changed only through orders.services (audit-logged).
    # Pickup and delivery are optional, charged separately, amounts typed by staff.
    pickup_fee = money_field(default=Decimal("0.00"))
    delivery_fee = money_field(default=Decimal("0.00"))
    # Copied from ShopSettings when the order is marked express (0 = not express).
    express_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    # Owner only. Either a naira amount or a percentage of items + express, never both.
    discount_amount = money_field(default=Decimal("0.00"))
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    discount_reason = models.CharField(max_length=300, blank=True)  # staff only, never shown to customers

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["customer_phone"]),
            models.Index(fields=["status"]),
            models.Index(fields=["created_at"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(pickup_fee__gte=0, delivery_fee__gte=0, express_percent__gte=0),
                                   name="order_charges_not_negative"),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0, discount_percent__gte=0, discount_percent__lte=100)
                & (Q(discount_amount=0) | Q(discount_percent=0)),
                name="order_discount_shape"),
        ]

    def __str__(self):
        return self.order_number

    @property
    def is_guest(self):
        return self.customer_id is None

    @property
    def is_express(self):
        return self.express_percent > 0

    @property
    def has_discount(self):
        return self.discount_amount > 0 or self.discount_percent > 0

    def get_total(self):
        """Total for one order. Uses the same SQL as lists, so the two can never disagree."""
        return Order.objects.with_total().values_list("total", flat=True).get(pk=self.pk)


class OrderItemQuerySet(models.QuerySet):
    def with_collected(self):
        """Adds `collected` (handed over so far) and `remaining` (= quantity - collected)."""
        collected = (CollectionLine.objects.filter(order_item=OuterRef("pk")).values("order_item")
                     .annotate(s=Sum("quantity")).values("s"))
        return self.annotate(
            collected=Coalesce(Subquery(collected, output_field=models.IntegerField()), Value(0))
        ).annotate(remaining=F("quantity") - F("collected"))


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="items")
    item_type = models.ForeignKey("catalog.ItemType", on_delete=models.PROTECT, related_name="+")
    service = models.ForeignKey("catalog.Service", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=200, blank=True, help_text="e.g. colour, brand, stains")
    quantity = models.PositiveIntegerField()
    # Copied from the catalog by the server when the item is added. Never from a form.
    unit_price = money_field()

    objects = OrderItemQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name="item_quantity_at_least_one"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="item_price_not_negative"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.name}"

    @property
    def name(self):
        """e.g. "Shirt – Dry cleaning"."""
        return f"{self.item_type.name} – {self.service.name}"

    @property
    def line_total(self):
        return self.quantity * self.unit_price


class OrderStatusHistory(AppendOnlyModel):
    """Every status change, with who and when. Never changed or deleted."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        STAFF = "staff", "Staff"
        CUSTOMER = "customer", "Customer"
        SYSTEM = "system", "System"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="status_history")
    from_status = models.CharField(max_length=20, choices=Order.Status.choices, blank=True)  # blank = new order
    to_status = models.CharField(max_length=20, choices=Order.Status.choices)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=300, blank=True)
    # Role of the actor who made this change. Blank for legacy rows awaiting backfill.
    role = models.CharField(max_length=20, choices=Role.choices, blank=True, default="")
    # True for rows whose role was set by the data migration, not the application.
    role_backfilled = models.BooleanField(default=False)

    class Meta:
        ordering = ["changed_at", "id"]
        verbose_name_plural = "order status history"

    def __str__(self):
        return f"{self.order}: {self.from_status or 'new'} -> {self.to_status}"


class CollectionApproval(AppendOnlyModel):
    """
    The owner allows ONE hand-over while money is still owed. Permanent record.
    It is used up by the hand-over that points to it, and stops being valid if the
    balance has gone up since it was given.
    """

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="collection_approvals")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    balance_at_approval = money_field()
    reason = models.CharField(max_length=300)
    approved_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-approved_at", "-id"]

    def __str__(self):
        return f"{self.order}: collection approved with {self.balance_at_approval} owed"


class Collection(AppendOnlyModel):
    """One hand-over of items to the customer. Permanent record."""

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="collections")
    handed_over_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    collected_by_name = models.CharField(max_length=150, help_text="Who took the items")
    collected_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=300, blank=True)
    # Set when this hand-over happened with money owed. One approval covers one hand-over.
    approval = models.OneToOneField(CollectionApproval, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="used_by")

    class Meta:
        ordering = ["collected_at", "id"]

    def __str__(self):
        return f"{self.order}: hand-over {self.collected_at:%Y-%m-%d %H:%M}"


class CollectionLine(AppendOnlyModel):
    collection = models.ForeignKey(Collection, on_delete=models.PROTECT, related_name="lines")
    order_item = models.ForeignKey(OrderItem, on_delete=models.PROTECT, related_name="collection_lines")
    quantity = models.PositiveIntegerField()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gte=1), name="collection_line_at_least_one"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.order_item.name}"


class Dispute(AppendOnlyModel):
    """
    A problem reported by the customer on a completed order.
    Append-only: disputes are never edited or deleted, only added.
    Visible to the customer who raised it and to all staff/owners.
    """
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="disputes")
    raised_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    message = models.TextField(max_length=1000)
    raised_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["raised_at", "id"]

    def __str__(self):
        return f"{self.order}: dispute by {self.raised_by}"
