from .models import SiteProfile


def site(request):
    """{{ site }}: the shop's public details, for the footer and public pages."""
    return {"site": SiteProfile.load()}
