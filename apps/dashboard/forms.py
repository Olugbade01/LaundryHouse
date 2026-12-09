from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model

from apps.accounts.models import normalize_email
from apps.catalog.models import Service
from apps.core.models import Branch
from apps.core.money import format_naira
from apps.core.phones import normalize_phone
from apps.finance.models import Transaction
from apps.orders.models import Order


class ServiceChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, service):
        return f"{service.name} ({format_naira(service.current_price)})"


def active_services():
    return Service.objects.filter(is_active=True)


class NewOrderForm(forms.Form):
    customer_name = forms.CharField(max_length=150)
    customer_phone = forms.CharField(max_length=30, label="Phone number")
    customer_whatsapp = forms.CharField(max_length=30, required=False, label="WhatsApp number (optional)",
                                        help_text="Leave empty if it is the same as the phone number.")
    customer_email = forms.EmailField(required=False, label="Email (optional)")
    account_email = forms.EmailField(
        required=False, label="Link to customer account (optional)",
        help_text="Email of the customer's account. Leave empty for a guest order.")
    branch = forms.ModelChoiceField(queryset=Branch.objects.filter(is_active=True), required=False)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.fields["branch"].queryset.exists():
            del self.fields["branch"]  # one shop, no branches set up: don't show the field

    def clean_customer_phone(self):
        try:
            return normalize_phone(self.cleaned_data["customer_phone"])
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean_customer_whatsapp(self):
        raw = self.cleaned_data.get("customer_whatsapp", "").strip()
        if not raw:
            return ""
        try:
            return normalize_phone(raw)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean_account_email(self):
        email = normalize_email(self.cleaned_data.get("account_email"))
        if not email:
            return None
        account = get_user_model().objects.filter(email=email, is_active=True).first()
        if account is None:
            raise forms.ValidationError("No active account has this email.")
        return account


class ItemForm(forms.Form):
    """One order line. There is deliberately no price field: the server uses the catalog price."""

    service = ServiceChoiceField(queryset=active_services(), required=False, empty_label="Choose a service",
                                 widget=forms.Select(attrs={"aria-label": "Service"}))
    quantity = forms.IntegerField(min_value=1, required=False,
                                  widget=forms.NumberInput(attrs={"placeholder": "Qty", "aria-label": "Quantity",
                                                                  "inputmode": "numeric"}))
    description = forms.CharField(max_length=200, required=False, label="Notes",
                                  widget=forms.TextInput(attrs={"placeholder": "e.g. colour, stains"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = active_services()

    def clean(self):
        data = super().clean()
        if data.get("service") and not data.get("quantity"):
            self.add_error("quantity", "Enter how many.")
        if data.get("quantity") and not data.get("service"):
            self.add_error("service", "Choose a service.")
        return data


ItemFormSet = forms.formset_factory(ItemForm, extra=4)


class AddItemForm(ItemForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].required = True
        self.fields["quantity"].required = True


class EditItemForm(forms.Form):
    quantity = forms.IntegerField(min_value=1)
    description = forms.CharField(max_length=200, required=False, label="Notes")


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=Order.Status.choices)
    note = forms.CharField(max_length=300, required=False)


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 2}))


class ServiceForm(forms.Form):
    name = forms.CharField(max_length=100)
    category = forms.CharField(max_length=50, required=False)
    price = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, label="Price (₦)")


class ServiceDetailsForm(forms.Form):
    name = forms.CharField(max_length=100)
    category = forms.CharField(max_length=50, required=False)
    is_active = forms.BooleanField(required=False, label="Available for new orders")


class PriceChangeForm(forms.Form):
    new_price = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, label="New price (₦)")
    reason = forms.CharField(max_length=200)


class OrderFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search",
                        widget=forms.TextInput(attrs={"placeholder": "Name, phone, email or order number",
                                                      "type": "search"}))
    status = forms.ChoiceField(choices=[("", "All statuses")] + list(Order.Status.choices), required=False)
    date_from = forms.DateField(required=False, label="From", widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, label="To", widget=forms.DateInput(attrs={"type": "date"}))
    owing = forms.BooleanField(required=False, label="Owes money")
    undelivered = forms.BooleanField(required=False, label="Items not yet collected")

    def clean(self):
        data = super().clean()
        if data.get("date_from") and data.get("date_to") and data["date_from"] > data["date_to"]:
            self.add_error("date_to", "This is before the 'From' date.")
        return data


# ---------- Guest-order links ----------

class LinkDecisionForm(forms.Form):
    decision = forms.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject")])
    note = forms.CharField(max_length=300, required=False,
                           help_text="Needed when rejecting. E.g. how you checked with the customer.")

    def clean(self):
        data = super().clean()
        if data.get("decision") == "reject" and not data.get("note", "").strip():
            self.add_error("note", "Say why you are rejecting it.")
        return data


# ---------- Money ----------

METHOD_CHOICES = [("", "How was it paid?")] + [(m.value, m.label) for m in Transaction.LIVE_METHODS]


class PaymentForm(forms.Form):
    # Shown in one row without labels, so each box carries a hint and a screen-reader label.
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), label="Amount (₦)",
                                widget=forms.NumberInput(attrs={"placeholder": "Amount (₦)", "aria-label": "Amount (₦)",
                                                                "step": "0.01", "inputmode": "decimal"}))
    method = forms.ChoiceField(choices=METHOD_CHOICES,
                               widget=forms.Select(attrs={"aria-label": "How it was paid"}))
    reference = forms.CharField(max_length=100, required=False, label="Reference (optional)",
                                help_text="Bank transfer or POS slip reference",
                                widget=forms.TextInput(attrs={"placeholder": "Reference (optional)",
                                                              "aria-label": "Transfer or POS reference (optional)"}))


class RefundForm(forms.Form):
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"), label="Amount (₦)")
    method = forms.ChoiceField(choices=METHOD_CHOICES, label="How was it paid back?")
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 2}))


class ReversalForm(forms.Form):
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 2}))


# ---------- Collection ----------

class CollectForm(forms.Form):
    """One number box per item still to be collected (fields are built from the order's items)."""

    collected_by_name = forms.CharField(max_length=150, label="Collected by",
                                        help_text="Name of the person taking the items")
    note = forms.CharField(max_length=300, required=False)

    def __init__(self, *args, items, **kwargs):
        super().__init__(*args, **kwargs)
        self.items = [i for i in items if i.remaining > 0]
        for item in self.items:
            self.fields[f"qty_{item.pk}"] = forms.IntegerField(
                min_value=0, max_value=item.remaining, initial=item.remaining, required=False,
                label=f"{item.service.name}{f' ({item.description})' if item.description else ''}",
                help_text=f"{item.remaining} of {item.quantity} still here")

    def item_fields(self):
        return [self[f"qty_{item.pk}"] for item in self.items]

    def quantities(self):
        return {item.pk: self.cleaned_data.get(f"qty_{item.pk}") or 0 for item in self.items}


class ApprovalForm(forms.Form):
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="Why the customer may take items before paying in full")


class CloseOrderForm(forms.Form):
    note = forms.CharField(max_length=300, required=False, label="Note (optional)")
