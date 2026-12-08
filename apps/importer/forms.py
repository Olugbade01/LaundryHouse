from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.catalog.models import Service
from apps.core.phones import normalize_phone
from apps.orders.models import Order

S = Order.Status


class UploadForm(forms.Form):
    file = forms.FileField(label="Invoice PDF", widget=forms.ClearableFileInput(attrs={"accept": "application/pdf"}))


def _phone(raw, required):
    raw = (raw or "").strip()
    if not raw and not required:
        return ""
    try:
        return normalize_phone(raw)
    except ValueError as exc:
        raise forms.ValidationError(str(exc)) from exc


class ImportForm(forms.Form):
    old_reference = forms.CharField(max_length=100, label="Old invoice number or book page",
                                    help_text="e.g. INV-0457, or Book 2 p.14. Each can be imported once.")
    original_date = forms.DateField(label="Date on the old record", widget=forms.DateInput(attrs={"type": "date"}))
    customer_name = forms.CharField(max_length=150)
    customer_phone = forms.CharField(max_length=30, label="Phone number")
    customer_whatsapp = forms.CharField(max_length=30, required=False, label="WhatsApp number (optional)",
                                        help_text="Leave empty if it is the same as the phone number.")
    customer_email = forms.EmailField(required=False, label="Email (optional)")
    status = forms.ChoiceField(choices=[(S.RECEIVED, S.RECEIVED.label), (S.PROCESSING, S.PROCESSING.label),
                                        (S.READY, S.READY.label)], label="Where the order is now")
    total_on_invoice = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False,
                                          label="Total on the old record (₦, optional)",
                                          help_text="If filled in, the items below must add up to this.")
    paid_before = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False,
                                     label="Already paid before (₦)", initial=Decimal("0.00"))
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def clean_customer_phone(self):
        return _phone(self.cleaned_data["customer_phone"], required=True)

    def clean_customer_whatsapp(self):
        return _phone(self.cleaned_data.get("customer_whatsapp"), required=False)

    def clean_original_date(self):
        value = self.cleaned_data["original_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("This date is in the future.")
        return value


class ServiceChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, service):
        return service.name if service.is_active else f"{service.name} (no longer offered)"


class ImportItemForm(forms.Form):
    """One line from the old record. The price is the OLD price, typed by the owner."""

    service = ServiceChoiceField(queryset=Service.objects.all(), required=False)
    description = forms.CharField(max_length=200, required=False, label="Notes")
    quantity = forms.IntegerField(min_value=1, required=False)
    unit_price = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False,
                                    label="Price each (₦)")
    collected = forms.IntegerField(min_value=0, required=False, label="Already collected")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = Service.objects.all()

    def clean(self):
        data = super().clean()
        if not data.get("service"):
            if data.get("quantity") or data.get("unit_price") is not None:
                self.add_error("service", "Choose a service.")
            return data
        if not data.get("quantity"):
            self.add_error("quantity", "Enter how many.")
        if data.get("unit_price") is None:
            self.add_error("unit_price", "Enter the price on the old record.")
        if (data.get("collected") or 0) > (data.get("quantity") or 0):
            self.add_error("collected", "More than the quantity.")
        return data


ImportItemFormSet = forms.formset_factory(ImportItemForm, extra=6)


def items_from(formset):
    return [
        {"service_id": f.cleaned_data["service"].pk, "quantity": f.cleaned_data["quantity"],
         "unit_price": f.cleaned_data["unit_price"], "description": f.cleaned_data.get("description", ""),
         "collected": f.cleaned_data.get("collected") or 0}
        for f in formset if f.cleaned_data.get("service")
    ]
