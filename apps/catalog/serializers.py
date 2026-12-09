from rest_framework import serializers

from .models import Product, ProductVariant


class VariantSerializer(serializers.ModelSerializer):
    size = serializers.StringRelatedField()
    color = serializers.StringRelatedField()
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = ["id", "sku", "size", "color", "in_stock"]

    def get_in_stock(self, variant):
        return variant.stock > 0


class ProductSerializer(serializers.ModelSerializer):
    category = serializers.StringRelatedField()
    variants = VariantSerializer(many=True)
    images = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ["id", "name", "slug", "sku", "category", "description", "price", "discount_price",
                  "is_new_arrival", "is_bestseller", "images", "variants"]

    def get_images(self, product):
        request = self.context["request"]
        return [request.build_absolute_uri(i.image.url) for i in product.images.all()]
