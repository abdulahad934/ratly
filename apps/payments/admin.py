from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """Read-only: payment results may only come from the gateway."""
    list_display = ["reference", "order", "provider", "amount", "status", "transaction_id", "created_at"]
    list_filter = ["provider", "status"]
    search_fields = ["reference", "transaction_id", "order__number"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
