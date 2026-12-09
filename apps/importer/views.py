"""Owner-only screens for importing old records (PDF invoices or the paper book)."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils.http import content_disposition_header
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.roles import owner_required

from . import pdf, services
from .forms import ImportForm, ImportItemFormSet, UploadForm, items_from
from .models import ImportDocument, ImportRecord


@owner_required
def start(request):
    """Upload an invoice PDF, or go to the form to type in a paper record."""
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            doc = services.upload_document(request.user, form.cleaned_data["file"], request=request)
        except ValidationError as exc:
            form.add_error("file", exc)
        else:
            return redirect("importer:from_document", doc_id=doc.pk)
    return render(request, "importer/start.html", {
        "form": form, "recent": ImportRecord.objects.select_related("order", "imported_by")[:30]})


def _import_page(request, document=None):
    initial = pdf.guess_fields(document.text) if document else {}
    form = ImportForm(request.POST or None, initial=initial)
    item_forms = ImportItemFormSet(request.POST or None, prefix="items")
    if request.method == "POST" and form.is_valid() and item_forms.is_valid():
        items = items_from(item_forms)
        if not items:
            form.add_error(None, "Add at least one item.")
        else:
            try:
                order = services.import_record(request.user, data=form.cleaned_data, items=items,
                                               document=document, request=request)
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
            else:
                messages.success(request, f"Imported as order {order.order_number}.")
                return redirect("dashboard:order_detail", number=order.order_number)
    return render(request, "importer/form.html", {
        "form": form, "item_forms": item_forms, "document": document,
        "guessed": sorted(initial) if document else [],
        "earlier": services.earlier_imports_of(document) if document else [],
    })


@owner_required
def from_paper(request):
    return _import_page(request)


@owner_required
def from_document(request, doc_id):
    return _import_page(request, get_object_or_404(ImportDocument, pk=doc_id))


@owner_required
def document_file(request, doc_id):
    """The original PDF. Owner only; uploaded files are never served publicly."""
    doc = get_object_or_404(ImportDocument, pk=doc_id)
    response = HttpResponse(bytes(doc.content), content_type="application/pdf")
    response["Content-Disposition"] = content_disposition_header(as_attachment=False, filename=doc.original_name)
    return response
