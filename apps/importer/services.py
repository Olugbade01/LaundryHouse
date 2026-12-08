"""
Importing old records (owner only). The owner uploads an old invoice PDF (or uses the paper
book), checks the pre-filled form, and saves. Each old record becomes a normal order with a
new ALH- number; the old reference is kept and can't be imported twice.
"""

from datetime import datetime, time
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.core.money import format_naira
from apps.finance.services import record_imported_payment
from apps.orders.services import create_imported_order

from . import pdf
from .models import ImportDocument, ImportRecord


def _require_owner(user):
    if not user.has_perm("accounts.import_records"):
        raise PermissionDenied("Only the owner can import old records.")


def upload_document(user, uploaded_file, request=None):
    """Save an invoice PDF and read its text. Returns the ImportDocument."""
    _require_owner(user)
    if uploaded_file.size > pdf.MAX_BYTES:
        raise ValidationError("The file is bigger than 10 MB.")
    data = uploaded_file.read()
    try:
        text = pdf.read_text(data)
    except pdf.PdfError as exc:
        raise ValidationError(str(exc)) from exc
    doc = ImportDocument(original_name=uploaded_file.name[:255], sha256=pdf.sha256(data), text=text,
                         uploaded_by=user)
    doc.file.save("invoice.pdf", ContentFile(data), save=False)  # stored under a generated name
    doc.save()
    record("import.upload", actor=user, obj=doc, details={"name": doc.original_name, "sha256": doc.sha256},
           request=request)
    return doc


def earlier_imports_of(doc):
    """Orders already imported from an identical PDF (same file contents)."""
    return ImportRecord.objects.filter(document__sha256=doc.sha256).exclude(document=doc).select_related("order")


@transaction.atomic
def import_record(user, *, data, items, document=None, request=None):
    """
    data: old_reference, original_date, customer_name, customer_phone, customer_whatsapp,
          customer_email, status, notes, paid_before, total_on_invoice (optional check)
    items: dicts with service_id, quantity, unit_price, description, collected
    """
    _require_owner(user)
    reference = data["old_reference"].strip()
    if not reference:
        raise ValidationError("Enter the old invoice number or book page.")
    if ImportRecord.objects.filter(old_reference__iexact=reference).exists():
        raise ValidationError(f"Old record {reference} has already been imported.")
    total = sum((Decimal(i["quantity"]) * i["unit_price"] for i in items), Decimal("0.00"))
    expected = data.get("total_on_invoice")
    if expected is not None and expected != total:
        raise ValidationError(f"The items add up to {format_naira(total)}, but the old record's total is "
                              f"{format_naira(expected)}. Check the items and prices.")

    when = timezone.make_aware(datetime.combine(data["original_date"], time(12, 0)))
    order = create_imported_order(
        user, customer_name=data["customer_name"], customer_phone=data["customer_phone"],
        customer_whatsapp=data.get("customer_whatsapp", ""), customer_email=data.get("customer_email", ""),
        created_at=when, status=data["status"], items=items, notes=data.get("notes", ""),
        old_reference=reference, request=request)
    paid = data.get("paid_before") or Decimal("0.00")
    if paid > 0:
        record_imported_payment(user, order, amount=paid, paid_at=when, old_reference=reference, request=request)
    ImportRecord.objects.create(
        order=order, old_reference=reference, document=document, original_date=data["original_date"],
        source=ImportRecord.Source.PDF if document else ImportRecord.Source.PAPER, imported_by=user)
    return order
