"""Public pages. Everything shown comes from the owner's website details and the live price list."""

from itertools import groupby

from django.http import Http404
from django.shortcuts import render

from apps.catalog.models import Service

from .models import SiteProfile


def home(request):
    return render(request, "website/home.html")


def prices(request):
    """Active services and today's prices, grouped by category. Hidden until the owner turns it on."""
    if not SiteProfile.load().show_prices:
        raise Http404
    services = Service.objects.filter(is_active=True).order_by("category", "name")
    groups = [(category or "Other", list(items)) for category, items in groupby(services, key=lambda s: s.category)]
    return render(request, "website/prices.html", {"groups": groups})


def contact(request):
    return render(request, "website/contact.html")


def about(request):
    return render(request, "website/about.html")
