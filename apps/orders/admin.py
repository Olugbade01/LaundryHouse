from django.contrib import admin

from .models import Collection, CollectionApproval, CollectionLine, Order, OrderItem, OrderStatusHistory


class ReadOnlyAdmin(admin.ModelAdmin):
    """View-only: orders are changed through the staff screens so rules and history apply."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    list_display = ["order_number", "customer_name", "customer_phone", "status", "created_at"]
    list_filter = ["status", "channel"]
    search_fields = ["order_number", "customer_name", "customer_phone", "customer_email"]
    inlines = [ItemInline]


@admin.register(OrderStatusHistory)
class OrderStatusHistoryAdmin(ReadOnlyAdmin):
    list_display = ["changed_at", "order", "from_status", "to_status", "changed_by", "note"]
    search_fields = ["order__order_number"]


class CollectionLineInline(ItemInline):
    model = CollectionLine


@admin.register(Collection)
class CollectionAdmin(ReadOnlyAdmin):
    list_display = ["collected_at", "order", "collected_by_name", "handed_over_by", "approval"]
    search_fields = ["order__order_number", "collected_by_name"]
    inlines = [CollectionLineInline]


@admin.register(CollectionApproval)
class CollectionApprovalAdmin(ReadOnlyAdmin):
    list_display = ["approved_at", "order", "balance_at_approval", "approved_by", "reason"]
    search_fields = ["order__order_number"]
