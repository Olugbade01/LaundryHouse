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
