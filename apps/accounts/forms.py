from django import forms
from django.contrib.auth import password_validation

from apps.core.phones import normalize_phone

from .models import normalize_email


class RegisterForm(forms.Form):
    full_name = forms.CharField(max_length=150, label="Full name")
    email = forms.EmailField()
    phone = forms.CharField(max_length=30, required=False, label="Phone number (optional)",
                            help_text="Helps us find orders you made before you had an account.")
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text=password_validation.password_validators_help_text_html())
    password2 = forms.CharField(label="Confirm password",
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_email(self):
        return normalize_email(self.cleaned_data["email"])

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        if not phone:
            return ""
        try:
            return normalize_phone(phone)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords don't match.")
        elif p1:
            # Check password strength against the same rules as the rest of the site.
            from .models import User
            candidate = User(email=data.get("email", ""), full_name=data.get("full_name", ""))
            try:
                password_validation.validate_password(p1, candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return data


class VerifyEmailForm(forms.Form):
    email = forms.EmailField()
    code = forms.CharField(max_length=6, min_length=6, label="6-digit code",
                           widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}))


class ResendCodeForm(forms.Form):
    email = forms.EmailField()


class StaffOTPForm(forms.Form):
    code = forms.CharField(
        max_length=6,
        min_length=6,
        label="6-digit WhatsApp code",
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code",
                                      "autofocus": True}),
    )
