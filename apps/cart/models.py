from django.conf import settings
from django.db import models

from apps.catalog.models import Product, ProductVariant


class Cart(models.Model):
    """Belongs to a customer, or to a visitor's session when user is empty."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True)
    reminded_at = models.DateTimeField("reminder sent", null=True, blank=True)

    def __str__(self):
        return f"Cart of {self.user or 'guest'}"


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE)
    quantity = models.PositiveSmallIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["cart", "variant"], name="unique_cart_variant")]

    @property
    def unit_price(self):
        """Wholesale tiers use the quantity of all this product's options in the bag (set by cart_items)."""
        return self.variant.unit_price(getattr(self, "product_quantity", self.quantity))

    @property
    def line_total(self):
        return self.unit_price * self.quantity


class WishlistItem(models.Model):
    """Saved products of signed-in customers (guests keep theirs in the session)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlist")
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="unique_wishlist_product")]
