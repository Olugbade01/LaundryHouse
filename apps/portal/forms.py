import re

from django import forms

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
