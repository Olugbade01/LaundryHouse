from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.append_only import AppendOnlyModel
from apps.core.money import money_field


class Service(models.Model):
    """Something the shop charges for, e.g. "Shirt - wash and iron"."""

    PER_ITEM = "per_item"
    # Only per-item pricing in v1. Per-kg is an open decision; it would be added here.
    PRICING_UNITS = [(PER_ITEM, "Per item")]

    name = models.CharField(max_length=100, unique=True)
    category = models.CharField(max_length=50, blank=True, help_text="e.g. Washing, Dry cleaning")
    pricing_unit = models.CharField(max_length=20, choices=PRICING_UNITS, default=PER_ITEM)
    # Change only through catalog.services.change_price(), which records the history.
    current_price = money_field()
    is_active = models.BooleanField(default=True, help_text="Inactive services can't be added to new orders.")

    class Meta:
        ordering = ["category", "name"]
        constraints = [
            models.CheckConstraint(condition=models.Q(current_price__gte=0), name="service_price_not_negative"),
        ]

    def __str__(self):
        return self.name


class PriceChange(AppendOnlyModel):
    """Permanent history of every price set for a service (including the first one)."""

    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="price_changes")
    old_price = money_field(null=True, blank=True)  # empty for a new service
    new_price = money_field()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-changed_at", "-id"]

    def __str__(self):
        return f"{self.service}: {self.old_price} -> {self.new_price}"
