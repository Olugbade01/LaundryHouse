from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """View-only: audit entries can be read and searched, never edited."""

    list_display = ["created_at", "action", "actor", "object_type", "object_id", "ip_address"]
    list_filter = ["action"]
    search_fields = ["action", "object_id", "actor__email"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
