from django.conf import settings


def business(request):
    """Makes {{ BUSINESS_NAME }} available in every template."""
    return {"BUSINESS_NAME": settings.BUSINESS_NAME}
