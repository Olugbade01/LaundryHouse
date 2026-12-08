from django.db import models


class Counter(models.Model):
    """
    Source of gap-free numbers (order numbers, receipt numbers).
    Never use directly: call apps.core.numbers.next_number().
    """

    name = models.CharField(max_length=50, unique=True)
    next_value = models.PositiveBigIntegerField(default=1)

    def __str__(self):
        return f"{self.name}: next {self.next_value}"


class Branch(models.Model):
    """A shop location. One shop for now; orders may optionally point to a branch."""

    name = models.CharField(max_length=100, unique=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "branches"
        ordering = ["name"]

    def __str__(self):
        return self.name
