"""
The price list is two lists and a price for each pair (owner's decision, 2026-12-12):

    ItemType  e.g. Shirt, Trouser, Duvet
    Service   e.g. Ironing Only, Dry Cleaning, Stain Removal
    Price     one row per (item type, service) the shop offers, e.g. Shirt + Dry Cleaning = ₦800

Only the owner changes any of these (catalog/services.py), and every price ever set is in PriceChange.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.append_only import AppendOnlyModel
from apps.core.money import money_field


class ItemType(models.Model):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True, help_text="Inactive item types can't be added to new orders.")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Service(models.Model):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True, help_text="Inactive services can't be added to new orders.")
    display_order = models.PositiveIntegerField(
        default=0,
        help_text="Order in which this service appears on the public website. Lower numbers come first. 0 = end of list.",
    )

    class Meta:
        ordering = ["display_order", "name"]

    def __str__(self):
        return self.name


class PriceQuerySet(models.QuerySet):
    def available(self):
        """Prices that can go on a new order: the price, its item type and its service are all active."""
        return self.filter(is_active=True, item_type__is_active=True, service__is_active=True)


class Price(models.Model):
    PER_ITEM = "per_item"
    # Only per-item pricing. Per-kg was decided against (owner, 2026-12-12).
    PRICING_UNITS = [(PER_ITEM, "Per item")]

    item_type = models.ForeignKey(ItemType, on_delete=models.PROTECT, related_name="prices")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="prices")
    pricing_unit = models.CharField(max_length=20, choices=PRICING_UNITS, default=PER_ITEM)
    # Change only through catalog.services.set_price(), which records the history.
    current_price = money_field()
    is_active = models.BooleanField(default=True, help_text="Turn off to stop offering this pair.")

    objects = PriceQuerySet.as_manager()

    class Meta:
        ordering = ["item_type__name", "service__name"]
        constraints = [
            models.UniqueConstraint(fields=["item_type", "service"], name="one_price_per_pair"),
            models.CheckConstraint(condition=models.Q(current_price__gte=0), name="price_not_negative"),
        ]

    def __str__(self):
        return f"{self.item_type.name} – {self.service.name}"


class PriceChange(AppendOnlyModel):
    """Permanent history of every price set for a pair (including the first one)."""

    price = models.ForeignKey(Price, on_delete=models.PROTECT, related_name="price_changes")
    old_price = money_field(null=True, blank=True)  # empty for a new price
    new_price = money_field()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-changed_at", "-id"]

    def __str__(self):
        return f"{self.price}: {self.old_price} -> {self.new_price}"


class ShopSettings(models.Model):
    """Single row of shop-wide pricing settings. Changed only through catalog.services."""

    express_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00"),
        help_text="Extra charge for express service, as a percentage of the items. 0 = no express service.")
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name_plural = "shop settings"
        constraints = [
            models.CheckConstraint(condition=models.Q(express_percent__gte=0), name="express_percent_not_negative"),
        ]

    def __str__(self):
        return "Shop settings"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
