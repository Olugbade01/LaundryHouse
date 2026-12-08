from django.contrib import admin

from .models import ImportDocument, ImportRecord


class ViewOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ImportRecord)
class ImportRecordAdmin(ViewOnly):
    list_display = ["old_reference", "order", "source", "original_date", "imported_by", "imported_at"]
    search_fields = ["old_reference", "order__order_number"]


@admin.register(ImportDocument)
class ImportDocumentAdmin(ViewOnly):
    list_display = ["original_name", "uploaded_by", "uploaded_at"]
    exclude = ["file"]  # open PDFs from the owner's import screen, not via a public link
