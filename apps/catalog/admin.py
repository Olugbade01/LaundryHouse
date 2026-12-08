from django.contrib import admin

from .models import PriceChange, Service


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    """View-only here: use the staff screens so price changes are recorded."""

    list_display = ["name", "category", "current_price", "is_active"]
    list_filter = ["category", "is_active"]
    search_fields = ["name"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PriceChange)
class PriceChangeAdmin(ServiceAdmin):
    list_display = ["changed_at", "service", "old_price", "new_price", "changed_by", "reason"]
    list_filter = []
    search_fields = ["service__name"]
