from django.conf import settings
from django.db import models
from django.utils import timezone


class ImportDocument(models.Model):
    """
    An uploaded old invoice PDF, kept as evidence. Not public: only the owner can open it.
    Stored in the database (max 10 MB each) because hosted disks are wiped on restart,
    and so it is included in the database backups.
    """

    content = models.BinaryField()
    original_name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64, db_index=True, help_text="Spots the same PDF uploaded twice")
    text = models.TextField(blank=True, help_text="Text read from the PDF")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-uploaded_at", "-id"]

    def __str__(self):
        return self.original_name


class ImportRecord(models.Model):
    """Links a new order to the old record it was typed in from."""

    class Source(models.TextChoices):
        PDF = "pdf", "PDF invoice"
        PAPER = "paper", "Paper book"

    order = models.OneToOneField("orders.Order", on_delete=models.PROTECT, related_name="import_record")
    old_reference = models.CharField(max_length=100, unique=True,
                                     help_text="Old invoice number, or book and page, e.g. Book 2 p.14")
    source = models.CharField(max_length=10, choices=Source.choices)
    document = models.ForeignKey(ImportDocument, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="records")
    original_date = models.DateField()
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    imported_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-imported_at", "-id"]

    def __str__(self):
        return f"{self.old_reference} -> {self.order}"
