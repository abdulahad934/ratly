from django.contrib import admin

from .models import (Brand, Category, Collection, Color, Inventory, Product, ProductImage, ProductVariant, Review, Size,
                     SizeChart)


class ImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1


class VariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 1


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["name", "sku", "category", "price", "discount_price", "status", "is_new_arrival", "is_bestseller"]
    list_filter = ["status", "category", "is_featured", "is_new_arrival", "is_bestseller"]
    search_fields = ["name", "sku"]
    inlines = [ImageInline, VariantInline]

    def get_exclude(self, request, obj=None):
        # What a pair costs to import is for people with finance access only.
        return [] if request.user.has_perm("dashboard.view_finance") else ["cost_price"]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "parent", "order", "is_active"]


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = ["variant", "quantity", "low_stock_level"]
    list_select_related = ["variant__product", "variant__size", "variant__color"]
    search_fields = ["variant__product__name", "variant__product__sku"]
    readonly_fields = ["variant"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        # Still allow removal as part of deleting a product or variant.
        return request.resolver_match.url_name != "catalog_inventory_delete"


@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    list_display = ["name", "is_featured", "order"]
    filter_horizontal = ["products"]


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ["product", "user", "rating", "is_approved", "created_at"]
    list_filter = ["is_approved", "rating"]


admin.site.register([Size, Color, Brand, SizeChart])
