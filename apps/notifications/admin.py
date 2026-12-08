from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """View only: shows what was sent to whom, and any email that failed."""

    list_display = ["order", "kind", "user", "email_to", "created_at", "emailed_at", "email_error"]
    list_filter = ["kind"]
    search_fields = ["order__order_number", "email_to", "user__email"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
