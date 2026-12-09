from django.conf import settings
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Adewumi LaundryHouse admin"
admin.site.site_title = "Adewumi LaundryHouse"

urlpatterns = [
    path("", include("apps.website.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("staff/import/", include("apps.importer.urls")),
    path("staff/", include("apps.dashboard.urls")),
    path("", include("apps.portal.urls")),
    path(settings.ADMIN_URL, admin.site.urls),
]
