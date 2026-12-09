from django import template

from apps.core.money import format_naira

register = template.Library()


@register.filter
def naira(value):
    """{{ amount|naira }} -> ₦12,500.00"""
    if value in (None, ""):
        return ""
    return format_naira(value)


@register.filter
def with_class(field, css):
    """{{ form.email|with_class:"form-control" }} adds CSS classes to a form field."""
    existing = field.field.widget.attrs.get("class", "")
    return field.as_widget(attrs={"class": f"{existing} {css}".strip()})


@register.filter
def phone_display(value):
    """+2348031234567 -> 0803 123 4567 (how Nigerian numbers are usually written)."""
    import phonenumbers

    try:
        number = phonenumbers.parse(value, None)
    except (phonenumbers.NumberParseException, TypeError):
        return value
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.NATIONAL)


# ---------- Design helpers ----------

# Simple line icons drawn for this project (24x24, stroke uses the text colour).
ICONS = {
    "home": "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
    "orders": "M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01",
    "plus": "M12 5v14M5 12h14",
    "tag": "M3 12V3h9l9 9-9 9zM7.5 7.5h.01",
    "search": "M4 11a7 7 0 1 0 14 0a7 7 0 1 0-14 0M20 20l-4-4",
    "wallet": "M3 7h18v13H3zM3 7l3-4h12l3 4M16 14h2",
    "basket": "M3 9h18l-2 11H5zM8 9l4-6 4 6M9 13v4M15 13v4",
    "clock": "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M12 7v5l3 3",
    "check": "M5 13l4 4L19 7",
    "phone": "M5 4h4l2 5-3 2a11 11 0 0 0 5 5l2-3 5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2",
    "chat": "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z",
    "pin": "M12 21s-7-6.5-7-12a7 7 0 0 1 14 0c0 5.5-7 12-7 12zM10 9a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
    "mail": "M3 5h18v14H3zM3 6l9 7 9-7",
    "user": "M4 21a8 8 0 0 1 16 0M8 7a4 4 0 1 0 8 0a4 4 0 1 0-8 0",
    "bell": "M6 16v-5a6 6 0 0 1 12 0v5l2 2H4zM10 21h4",
    "logout": "M15 4h4v16h-4M10 17l5-5-5-5M15 12H3",
    "globe": "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
    "upload": "M12 16V4M7 9l5-5 5 5M4 20h16",
    "link": "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
    "shirt": "M8 3L3 6l2 5 3-1v11h8V10l3 1 2-5-5-3c0 2-2 3-4 3S8 5 8 3z",
    "sparkle": "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z",
    "receipt": "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
    "arrow": "M5 12h14M13 6l6 6-6 6",
    "alert": "M12 3l10 18H2zM12 10v4M12 17h.01",
    "box": "M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10",
}


@register.simple_tag
def icon(name, size=20, css=""):
    """{% icon "orders" %} -> a small inline SVG icon (decorative, hidden from screen readers)."""
    from django.utils.html import format_html

    return format_html(
        '<svg class="icon {}" width="{}" height="{}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
        '<path d="{}"/></svg>', css, size, size, ICONS.get(name, ""))


@register.filter
def status_class(status):
    """{{ order.status|status_class }} -> CSS class for the coloured status pill."""
    return f"status status-{status}"


@register.filter
def startswith(value, prefix):
    """{% if request.resolver_match.view_name|startswith:"dashboard:order" %} for menu highlighting."""
    return str(value or "").startswith(prefix)
