from django.contrib import admin

from .models import Branch, Counter


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active"]


@admin.register(Counter)
class CounterAdmin(admin.ModelAdmin):
    # Read-only: changing a counter by hand would break gap-free numbering.
    list_display = ["name", "next_value"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
