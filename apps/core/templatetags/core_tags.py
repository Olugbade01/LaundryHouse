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
