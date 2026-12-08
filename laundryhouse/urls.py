from django.contrib import admin
from django.urls import include, path

from apps.core.views import home

admin.site.site_header = "Adewumi LaundryHouse admin"
admin.site.site_title = "Adewumi LaundryHouse"

urlpatterns = [
    path("", home, name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("staff/", include("apps.dashboard.urls")),
    path("", include("apps.portal.urls")),
    path("admin/", admin.site.urls),
]
