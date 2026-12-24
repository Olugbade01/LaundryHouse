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
    "instagram": "M8 3h8a5 5 0 0 1 5 5v8a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5V8a5 5 0 0 1 5-5zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM17.5 6.5h.01",
    "iron":        "M3 17h18M5 17V9h8l4 4v4M9 9v4",
    "hanger":      "M12 3a2 2 0 0 1 1 3.73V8l8 9H3l8-9V6.73A2 2 0 0 1 12 3z",
    "sparkles":    "M9 2l1.5 4.5L15 8l-4.5 1.5L9 14l-1.5-4.5L3 8l4.5-1.5zM18 14l.75 2.25L21 17l-2.25.75L18 20l-.75-2.25L15 17l2.25-.75z",
    "drop":        "M12 3C8 8 5 11.5 5 15a7 7 0 0 0 14 0c0-3.5-3-7-7-12z",
    "scissors":    "M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM20 4L8.12 15.88M14.47 14.48L20 20M8.12 8.12 12 12",
    "layers":      "M2 17l10 5 10-5M2 12l10 5 10-5M12 2L2 7l10 5 10-5-10-5z",
    "truck":       "M1 3h15v13H1zM16 8h4l3 3v5h-7V8zM5 19a2 2 0 1 0 4 0 2 2 0 0 0-4 0zM17 19a2 2 0 1 0 4 0 2 2 0 0 0-4 0z",
    "star":        "M12 2l3 6.5 7 1-5 4.9 1.2 7L12 18l-6.2 3.4L7 14.4 2 9.5l7-1z",
    "zap":         "M13 2L3 14h9l-1 8 10-12h-9l1-8z",
    "wind":        "M9.59 4.59A2 2 0 1 1 11 8H2M12.59 19.41A2 2 0 1 0 14 16H2M17.73 7.73A2.5 2.5 0 1 1 19.5 12H2",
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


@register.filter
def dict_get(d, key):
    """{{ my_dict|dict_get:key }} — look up a key in a dict in a template."""
    if isinstance(d, dict):
        return d.get(key)
    return None


@register.filter(is_safe=True)
def safe_json(value):
    """{{ value|safe_json }} — serialize a Python value to JSON safe for inline use via data-* attributes.

    IMPORTANT: use this only on server-controlled data (query results, PKs, settings).
    Never pass user-supplied strings through this filter — use Django's template escaping for those.
    """
    import json
    from django.utils.html import mark_safe

    # Escape </script> so the JSON can't break out of a <script> block.
    return mark_safe(json.dumps(value).replace("</", "<\\/"))
