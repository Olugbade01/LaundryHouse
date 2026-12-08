from django.contrib import admin

from apps.orders.admin import ReadOnlyAdmin

from .models import Receipt, Transaction


@admin.register(Transaction)
class TransactionAdmin(ReadOnlyAdmin):
    """View-only: money is recorded through the staff screens."""

    list_display = ["recorded_at", "order", "kind", "amount", "method", "reference", "recorded_by"]
    list_filter = ["kind", "method"]
    search_fields = ["order__order_number", "reference"]


@admin.register(Receipt)
class ReceiptAdmin(ReadOnlyAdmin):
    list_display = ["receipt_number", "kind", "transaction", "issued_at", "issued_by"]
    list_filter = ["kind"]
    search_fields = ["receipt_number", "transaction__order__order_number"]
