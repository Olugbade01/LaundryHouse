from django import forms

from apps.core.phones import normalize_phone

from .models import SiteProfile


class SiteProfileForm(forms.ModelForm):
    class Meta:
        model = SiteProfile
        fields = ["tagline", "about", "address", "opening_hours", "phone", "whatsapp", "email", "map_url",
                  "show_prices"]
        widgets = {
            "about": forms.Textarea(attrs={"rows": 3}),
            "address": forms.Textarea(attrs={"rows": 2}),
            "opening_hours": forms.Textarea(attrs={"rows": 4}),
        }
        labels = {"whatsapp": "WhatsApp number", "map_url": "Map link", "show_prices": "Show prices on the website"}

    def _phone(self, name):
        raw = (self.cleaned_data.get(name) or "").strip()
        if not raw:
            return ""
        try:
            return normalize_phone(raw)
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean_phone(self):
        return self._phone("phone")

    def clean_whatsapp(self):
        return self._phone("whatsapp")

    def clean_map_url(self):
        url = self.cleaned_data.get("map_url", "")
        if url and not url.startswith("https://"):
            raise forms.ValidationError("Use a link that starts with https://")
        return url
