"""
The money ledger. Every movement of money is one Transaction row, and rows are
never changed or deleted. Mistakes are fixed by adding a reversal row.

    net paid = sum of all transaction amounts for the order
    balance  = order total - net paid          (always calculated, never stored)
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.append_only import AppendOnlyModel
from apps.core.money import money_field


class Transaction(AppendOnlyModel):
    class Kind(models.TextChoices):
        PAYMENT = "payment", "Payment"      # money in: amount > 0
        REFUND = "refund", "Refund"         # money out: amount < 0
        REVERSAL = "reversal", "Reversal"   # cancels a mistaken payment or refund

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        POS = "pos", "POS"
        # Only for money paid before this system, typed in from an old record by the owner.
        IMPORTED = "imported", "Paid before (old record)"
        # Online payment comes later.

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="transactions")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    amount = money_field(help_text="Positive for money in, negative for money out.")
    method = models.CharField(max_length=20, choices=Method.choices, blank=True)
    reference = models.CharField(max_length=100, blank=True, help_text="Bank or POS slip reference")
    reason = models.CharField(max_length=300, blank=True)
    # A reversal points to the transaction it cancels. One reversal per transaction at most.
    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="reversed_by")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["recorded_at", "id"]
        constraints = [
            # The database itself refuses rows that break the ledger's shape.
            models.CheckConstraint(
                name="transaction_shape",
                condition=(
                    Q(kind="payment", amount__gt=0, reverses__isnull=True) & ~Q(method="")
                    | Q(kind="refund", amount__lt=0, reverses__isnull=True) & ~Q(method="")
                    | Q(kind="reversal", reverses__isnull=False) & ~Q(amount=0)
                ),
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.amount} on {self.order}"

    # Methods staff can choose for money taken today ("imported" is only for old records).
    LIVE_METHODS = [Method.CASH, Method.BANK_TRANSFER, Method.POS]

    @property
    def is_reversed(self):
        return hasattr(self, "reversed_by")


class Receipt(AppendOnlyModel):
    """
    A numbered document for a payment (receipt) or a refund (refund slip).
    Both share the gap-free ALH-R- sequence. Reversals get no document.
    The order total and balance at the time are kept so a reprint shows what was true then.
    """

    class Kind(models.TextChoices):
        PAYMENT = "payment", "Payment receipt"
        REFUND = "refund", "Refund"

    receipt_number = models.CharField(max_length=20, unique=True)
    transaction = models.OneToOneField(Transaction, on_delete=models.PROTECT, related_name="receipt")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    order_total_at_issue = money_field()
    balance_after = money_field()
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    issued_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-issued_at", "-id"]

    def __str__(self):
        return self.receipt_number
