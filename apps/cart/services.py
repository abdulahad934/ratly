from django.db import transaction
from django.db.models import Sum

from apps.catalog.models import Product, ProductVariant

from .models import Cart, CartItem, WishlistItem

MAX_PER_ITEM = Product.RETAIL_MAX  # retail products; wholesale products allow Product.WHOLESALE_MAX


def get_cart(request, create=False):
    if request.user.is_authenticated:
        if create:
            return Cart.objects.get_or_create(user=request.user)[0]
        return Cart.objects.filter(user=request.user).first()
    cart = None
    if cart_id := request.session.get("cart_id"):
        cart = Cart.objects.filter(pk=cart_id, user=None).first()
    if cart is None and create:
        cart = Cart.objects.create()
        request.session["cart_id"] = cart.pk
    return cart


def cart_items(cart):
    if cart is None:
        return []
    items = list(cart.items.select_related(
        "variant__product__category__parent", "variant__size", "variant__color",
        "variant__inventory",
    ).prefetch_related("variant__product__images", "variant__product__price_tiers"))
    # Wholesale tiers and the minimum order count all options of a product together.
    per_product = {}
    for item in items:
        per_product[item.variant.product_id] = per_product.get(item.variant.product_id, 0) + item.quantity
    for item in items:
        item.product_quantity = per_product[item.variant.product_id]
    return items


def moq_problem(items):
    """The first product in the bag below its minimum order quantity, as a message ("" if none)."""
    seen = set()
    for item in items:
        product = item.variant.product
        if product.pk not in seen and item.product_quantity < product.moq:
            return (f"{product.name} has a minimum order of {product.moq} {product.get_unit_display()}"
                    f"{'s' if product.moq > 1 else ''} (all options together). You have {item.product_quantity}.")
        seen.add(product.pk)
    return ""


def is_sellable(variant):
    product, category = variant.product, variant.product.category
    return (product.status == Product.Status.ACTIVE and category.is_active
            and (category.parent is None or category.parent.is_active))


def cart_count(request):
    cart = get_cart(request)
    return (cart.items.aggregate(n=Sum("quantity"))["n"] or 0) if cart else 0


@transaction.atomic
def set_quantity(cart, variant, quantity, add=False):
    """Set (or add to) the quantity of a variant. Returns (saved quantity, message)."""
    item = CartItem.objects.filter(cart=cart, variant=variant).first()
    wanted = quantity + (item.quantity if item and add else 0)
    product = variant.product
    allowed = min(wanted, variant.stock, product.max_quantity)
    if not is_sellable(variant) or allowed < 1:
        if item and (not add or not is_sellable(variant)):
            item.delete()
        return 0, "Sorry, this item is out of stock." if wanted > 0 else ""
    others = (CartItem.objects.filter(cart=cart, variant__product=product).exclude(variant=variant)
              .aggregate(n=Sum("quantity"))["n"] or 0)
    if allowed + others < product.moq:
        unit = product.get_unit_display() + ("s" if product.moq > 1 else "")
        if wanted + others >= product.moq:  # enough was asked for, but not enough is in stock
            return 0, f"Sorry, there is not enough stock to meet the minimum order of {product.moq} {unit}."
        return 0, f"The minimum order for {product.name} is {product.moq} {unit} (all options together)."
    CartItem.objects.update_or_create(cart=cart, variant=variant, defaults={"quantity": allowed})
    if allowed < wanted:
        return allowed, f"You can have at most {allowed} of this item in your bag."
    return allowed, ""


def wishlist_ids(request):
    if request.user.is_authenticated:
        return set(WishlistItem.objects.filter(user=request.user).values_list("product_id", flat=True))
    return set(request.session.get("wishlist", []))


def toggle_wishlist(request, product):
    """Returns True when the product is now saved."""
    if request.user.is_authenticated:
        item, created = WishlistItem.objects.get_or_create(user=request.user, product=product)
        if not created:
            item.delete()
        return created
    ids = request.session.get("wishlist", [])
    saved = product.pk not in ids
    ids = [*ids, product.pk][-100:] if saved else [i for i in ids if i != product.pk]
    request.session["wishlist"] = ids
    return saved


def merge_guest_data(request, user):
    """After sign-in, move the visitor's cart and wishlist into the account."""
    if cart_id := request.session.pop("cart_id", None):
        guest = Cart.objects.filter(pk=cart_id, user=None).first()
        if guest:
            cart, _ = Cart.objects.get_or_create(user=user)
            for item in cart_items(guest):
                set_quantity(cart, item.variant, item.quantity, add=True)
            guest.delete()
    ids = request.session.pop("wishlist", [])
    for product in Product.objects.filter(pk__in=ids):
        WishlistItem.objects.get_or_create(user=user, product=product)


def get_variant(variant_id):
    return ProductVariant.objects.select_related(
        "product__category__parent", "inventory", "size", "color").filter(pk=variant_id).first()
