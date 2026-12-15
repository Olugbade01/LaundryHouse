from django.contrib import admin

from .models import ItemType, Price, PriceChange, Service, ShopSettings


class ReadOnlyAdmin(admin.ModelAdmin):
    """View-only here: use the staff screens so every change is checked and recorded."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ItemType)
class ItemTypeAdmin(ReadOnlyAdmin):
    list_display = ["name", "is_active"]
    search_fields = ["name"]


@admin.register(Service)
class ServiceAdmin(ReadOnlyAdmin):
    list_display = ["name", "is_active"]
    search_fields = ["name"]


@admin.register(Price)
class PriceAdmin(ReadOnlyAdmin):
    list_display = ["item_type", "service", "current_price", "is_active"]
    list_filter = ["is_active", "service"]
    search_fields = ["item_type__name", "service__name"]


@admin.register(PriceChange)
class PriceChangeAdmin(ReadOnlyAdmin):
    list_display = ["changed_at", "price", "old_price", "new_price", "changed_by", "reason"]
    search_fields = ["price__item_type__name", "price__service__name"]


@admin.register(ShopSettings)
class ShopSettingsAdmin(ReadOnlyAdmin):
    list_display = ["express_percent", "updated_at"]
