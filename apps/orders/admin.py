from django.contrib import admin

from .models import Coupon, Order, OrderEvent, OrderItem


class ReadOnlyInline(admin.TabularInline):
    extra = 0

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ItemInline(ReadOnlyInline):
    model = OrderItem


class EventInline(ReadOnlyInline):
    model = OrderEvent


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """Contact details can be corrected here. Status changes go through /dashboard/ so stock stays right."""
    list_display = ["number", "full_name", "phone", "total", "payment_method", "payment_status", "status", "created_at"]
    list_filter = ["status", "payment_status", "payment_method", "created_at"]
    search_fields = ["number", "full_name", "phone", "email"]
    readonly_fields = ["number", "user", "status", "payment_method", "payment_status", "paid_at", "subtotal",
                       "discount", "delivery_charge", "total", "coupon", "coupon_code", "created_at"]
    inlines = [ItemInline, EventInline]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ["code", "kind", "value", "used_count", "usage_limit", "ends_at", "is_active"]
    readonly_fields = ["used_count"]
    search_fields = ["code"]
