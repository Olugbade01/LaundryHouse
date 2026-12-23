import re

from django import forms

from apps.catalog.models import ItemType, Price, Service
from apps.core.numbers import format_order_number
from apps.core.phones import normalize_phone


def clean_order_number(raw):
    """Accept 'ALH-000123', 'alh-123' or just '123' and return 'ALH-000123'."""
    digits = re.sub(r"\D", "", raw or "")
    if not digits or len(digits) > 9:
        raise forms.ValidationError("Enter the order number from your ticket, e.g. ALH-000123.")
    return format_order_number(int(digits))


def clean_phone_field(raw, required=True):
    raw = (raw or "").strip()
    if not raw and not required:
        return ""
    try:
        return normalize_phone(raw)
    except ValueError as exc:
        raise forms.ValidationError(str(exc)) from exc


class TrackForm(forms.Form):
    order_number = forms.CharField(max_length=20, label="Order number",
                                   widget=forms.TextInput(attrs={"placeholder": "ALH-000123"}))
    phone = forms.CharField(max_length=30, label="Phone number used for the order",
                            widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}))

    def clean_order_number(self):
        return clean_order_number(self.cleaned_data["order_number"])

    def clean_phone(self):
        return clean_phone_field(self.cleaned_data["phone"])


class ClaimForm(forms.Form):
    order_number = forms.CharField(max_length=20, label="Order number from your ticket",
                                   widget=forms.TextInput(attrs={"placeholder": "ALH-000123"}))

    def clean_order_number(self):
        return clean_order_number(self.cleaned_data["order_number"])


class DetailsForm(forms.Form):
    full_name = forms.CharField(max_length=150, label="Full name")
    phone = forms.CharField(max_length=30, required=False, label="Phone number",
                            help_text="The number you give at the shop. Helps us match orders to your account.",
                            widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}))

    def clean_phone(self):
        return clean_phone_field(self.cleaned_data.get("phone"), required=False)


# ---------- Online order placement ----------

WALK_IN = "walk_in"
PICKUP = "pickup"

DELIVERY_CHOICES = [
    (WALK_IN, "Walk-in — I'll drop off my items at the shop"),
    (PICKUP, "Pickup — send someone to collect from my address"),
]


class OrderItemForm(forms.Form):
    """One item line: item type, service, quantity, optional description."""
    item_type = forms.ModelChoiceField(
        queryset=ItemType.objects.filter(is_active=True).order_by("name"),
        label="Item type",
        empty_label="Select item type",
    )
    service = forms.ModelChoiceField(
        queryset=Service.objects.filter(is_active=True).order_by("display_order", "name"),
        label="Service",
        empty_label="Select service",
    )
    quantity = forms.IntegerField(min_value=1, max_value=999, label="Qty", initial=1)
    description = forms.CharField(
        max_length=200, required=False, label="Note (optional)",
        help_text="e.g. colour, stains",
        widget=forms.TextInput(attrs={"placeholder": "e.g. blue, has stain on collar"}),
    )

    def clean(self):
        cleaned = super().clean()
        item_type = cleaned.get("item_type")
        service = cleaned.get("service")
        if item_type and service:
            price = Price.objects.available().filter(item_type=item_type, service=service).first()
            if price is None:
                raise forms.ValidationError(
                    f"We don't offer {service.name} for {item_type.name}. "
                    "Choose a different combination."
                )
            cleaned["price"] = price
        return cleaned


# A management form + at least one item row. Using a plain formset (no model) keeps things simple.
OrderItemFormSet = forms.formset_factory(OrderItemForm, extra=1, min_num=1, validate_min=True)


class DisputeForm(forms.Form):
    message = forms.CharField(
        max_length=1000,
        label="Describe the problem",
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Tell us what went wrong with your order…"}),
    )


class PlaceOrderForm(forms.Form):
    delivery_type = forms.ChoiceField(
        choices=DELIVERY_CHOICES,
        widget=forms.RadioSelect,
        label="How would you like to drop off your laundry?",
        initial=WALK_IN,
    )
    delivery_address = forms.CharField(
        max_length=500,
        required=False,
        label="Your address",
        help_text=(
            "We charge ₦1,000 per kilometre. "
            "A staff member will call you to confirm the exact fee before pickup."
        ),
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Street, area, city"}),
    )
    notes = forms.CharField(
        max_length=500, required=False, label="Any notes for us? (optional)",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "e.g. fabric care instructions"}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("delivery_type") == PICKUP and not (cleaned.get("delivery_address") or "").strip():
            self.add_error("delivery_address", "Enter your address so we know where to collect from.")
        return cleaned
