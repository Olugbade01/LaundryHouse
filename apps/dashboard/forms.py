from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model

from apps.accounts.models import normalize_email
from apps.catalog.models import ItemType, Price, Service, ShopSettings
from apps.core.models import Branch
from apps.core.money import format_naira
from apps.core.phones import normalize_phone
from apps.finance.models import Transaction
from apps.orders.models import Order


def price_choices(prices, empty_label="Choose item and service", show_price=True):
    """Choices grouped by item type, e.g. Shirt: "Dry cleaning (₦800.00)"."""
    groups = {}
    for price in prices.select_related("item_type", "service"):
        label = price.service.name
        if show_price:
            label += f" ({format_naira(price.current_price)})"
        if not price.is_active or not price.item_type.is_active or not price.service.is_active:
            label += " (no longer offered)"
        groups.setdefault(price.item_type.name, []).append((price.pk, label))
    return [("", empty_label)] + list(groups.items())


def price_field(**kwargs):
    """Picks a Price row by id. Only the id is posted; the amount always comes from the database."""
    return forms.TypedChoiceField(coerce=int, empty_value=None, required=False,
                                  widget=forms.Select(attrs={"aria-label": "Item and service"}), **kwargs)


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
    """One order line. There is deliberately no amount field: the server uses the price list."""

    price = price_field()
    quantity = forms.IntegerField(min_value=1, required=False,
                                  widget=forms.NumberInput(attrs={"placeholder": "Qty", "aria-label": "Quantity",
                                                                  "inputmode": "numeric"}))
    description = forms.CharField(max_length=200, required=False, label="Notes",
                                  widget=forms.TextInput(attrs={"placeholder": "e.g. colour, stains"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["price"].choices = price_choices(Price.objects.available())

    def clean(self):
        data = super().clean()
        if data.get("price") and not data.get("quantity"):
            self.add_error("quantity", "Enter how many.")
        if data.get("quantity") and not data.get("price"):
            self.add_error("price", "Choose an item and service.")
        return data


ItemFormSet = forms.formset_factory(ItemForm, extra=4)


class AddItemForm(ItemForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["price"].required = True
        self.fields["quantity"].required = True


class EditItemForm(forms.Form):
    quantity = forms.IntegerField(min_value=1)
    description = forms.CharField(max_length=200, required=False, label="Notes")


def _fee_field(label):
    return forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False, label=label,
                              widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal",
                                                              "placeholder": "0.00"}))


class FeesForm(forms.Form):
    """Pickup and delivery are charged separately. Leave empty (or 0) for none."""

    pickup_fee = _fee_field("Pickup charge (₦)")
    delivery_fee = _fee_field("Delivery charge (₦)")

    def clean(self):
        data = super().clean()
        for name in ("pickup_fee", "delivery_fee"):
            data[name] = data.get(name) or Decimal("0.00")
        return data


class NewOrderChargesForm(FeesForm):
    express = forms.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        percent = ShopSettings.load().express_percent
        if percent > 0:
            self.fields["express"].label = f"Express service (+{percent.normalize():f}% on the items)"
        else:
            del self.fields["express"]  # the owner hasn't set an express charge yet


class DiscountForm(forms.Form):
    AMOUNT, PERCENT = "amount", "percent"
    kind = forms.ChoiceField(choices=[(AMOUNT, "Amount (₦)"), (PERCENT, "Percentage (%)")], label="Discount as")
    value = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, label="Amount or percentage",
                               widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}))
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="Kept in the records. Customers don't see it.")

    def service_kwargs(self):
        data = self.cleaned_data
        if data["kind"] == self.PERCENT:
            return {"amount": 0, "percent": data["value"], "reason": data["reason"]}
        return {"amount": data["value"], "percent": 0, "reason": data["reason"]}


class RemoveDiscountForm(forms.Form):
    reason = forms.CharField(max_length=300, label="Reason for removing it")


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=Order.Status.choices)
    expected_status = forms.ChoiceField(choices=Order.Status.choices, widget=forms.HiddenInput())
    note = forms.CharField(max_length=300, required=False)
    reason = forms.CharField(max_length=300, required=False,
                             widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="Required for backward moves (owner only).")


class StatusConflictForm(forms.Form):
    """Confirmation form shown when a stale-status conflict is detected."""

    expected_status = forms.ChoiceField(choices=Order.Status.choices, widget=forms.HiddenInput())
    to_status = forms.ChoiceField(choices=Order.Status.choices, widget=forms.HiddenInput())
    note = forms.CharField(max_length=300, required=False)
    reason = forms.CharField(max_length=300, required=False,
                             widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="Required for backward moves (owner only).")


class CancelForm(forms.Form):
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 2}))


# ---------- Price list (owner) ----------

class NameForm(forms.Form):
    """Adding an item type or a service."""

    name = forms.CharField(max_length=100)


class NameEditForm(forms.Form):
    name = forms.CharField(max_length=100)
    is_active = forms.BooleanField(required=False, label="Available for new orders")
    display_order = forms.IntegerField(
        required=False, min_value=0, label="Display order (website tab position)",
        help_text="Lower numbers appear first. Leave blank to keep the current value.",
        widget=forms.NumberInput(attrs={"min": "0"}),
    )


class PriceAddForm(forms.Form):
    item_type = forms.ModelChoiceField(queryset=ItemType.objects.all(), empty_label="Item type")
    service = forms.ModelChoiceField(queryset=Service.objects.all(), empty_label="Service")
    price = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, label="Price (₦)",
                               widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal",
                                                               "placeholder": "Price (₦)"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item_type"].queryset = ItemType.objects.filter(is_active=True)
        self.fields["service"].queryset = Service.objects.filter(is_active=True)


class PriceChangeForm(forms.Form):
    new_price = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0, label="New price (₦)")
    reason = forms.CharField(max_length=200)


class ExpressForm(forms.Form):
    express_percent = forms.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=500,
                                         label="Express charge (%)",
                                         help_text="Added on top of the items for express orders. 0 = no express.")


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
                label=f"{item.name}{f' ({item.description})' if item.description else ''}",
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


# ---------- Owner: staff management ----------

class CreateStaffForm(forms.Form):
    full_name = forms.CharField(max_length=150, label="Full name")
    email = forms.EmailField()
    phone = forms.CharField(max_length=30, required=False, label="Phone number (optional)")

    def clean_email(self):
        from apps.accounts.models import normalize_email
        return normalize_email(self.cleaned_data["email"])

    def clean_phone(self):
        from apps.core.phones import normalize_phone
        phone = self.cleaned_data.get("phone", "").strip()
        if not phone:
            return ""
        try:
            return normalize_phone(phone)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc


# ---------- Owner: edit transaction reference / reason ----------

class EditTransactionForm(forms.Form):
    reference = forms.CharField(
        max_length=100, required=False, label="Reference",
        help_text="Bank transfer or POS slip reference",
        widget=forms.TextInput(attrs={"placeholder": "Reference (optional)"}),
    )
    reason = forms.CharField(
        max_length=300, required=False, label="Reason / note",
        widget=forms.Textarea(attrs={"rows": 2}),
    )
