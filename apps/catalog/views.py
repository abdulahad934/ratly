import json
import re
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from rest_framework import permissions, viewsets

from apps.cart.models import WishlistItem
from apps.core.site import site
from apps.core.templatetags.store import thumb
from apps.orders.models import Order, OrderItem

from .forms import ReviewForm
from .models import Category, Collection, Color, Product, Size
from .serializers import ProductSerializer

SORTS = {
    "newest": ("Newest", ["-created_at", "-id"]),
    "popular": ("Most popular", ["-popularity", "-is_featured", "-is_bestseller", "-id"]),
    "price": ("Price: low to high", ["final_price", "id"]),
    "-price": ("Price: high to low", ["-final_price", "id"]),
    "name": ("Name: A to Z", ["name", "id"]),
}


def with_popularity(products):
    """Score products by real customer interest: 3 points per unit ordered, 1 per wishlist save."""
    sold = OrderItem.objects.filter(product=OuterRef("pk")).exclude(
        order__status__in=[Order.Status.CANCELLED, Order.Status.RETURNED, Order.Status.AWAITING_PAYMENT],
    ).order_by().values("product").annotate(n=Sum("quantity")).values("n")
    saved = WishlistItem.objects.filter(product=OuterRef("pk")).order_by().values("product").annotate(
        n=Count("pk")).values("n")
    return products.annotate(popularity=Coalesce(Subquery(sold), 0) * 3 + Coalesce(Subquery(saved), 0))


def money(value):
    try:
        amount = Decimal(value)
        return amount if amount.is_finite() and 0 <= amount < 10**8 else None
    except (InvalidOperation, TypeError):
        return None


def listing(request, products, title, intro="", category=None, default_sort="newest", **extra):
    """Shared product listing with filters, sorting and pages."""
    get = request.GET
    base = products
    children = category.children.filter(is_active=True) if category else []
    departments = [] if category else Category.objects.filter(parent=None, is_active=True)
    if not category and (dept := get.get("cat")):
        products = products.filter(Q(category__slug=dept) | Q(category__parent__slug=dept))
    if get.get("sale"):
        products = products.on_sale()
    if get.get("new"):
        products = products.filter(is_new_arrival=True)
    if get.get("wholesale"):
        products = products.wholesale()
    if get.get("dropship"):
        products = products.filter(dropshipping=True)
    if sub := get.get("sub"):
        products = products.filter(category__slug=sub)
    # Size, colour and stock must match on the same variant.
    variant = Q()
    sizes = [s for s in get.getlist("size") if s.isdecimal()]
    colors = [c for c in get.getlist("color") if c.isdecimal()]
    if sizes:
        variant &= Q(variants__size__in=sizes)
    if colors:
        variant &= Q(variants__color__in=colors)
    if get.get("stock"):
        variant &= Q(variants__inventory__quantity__gt=0)
    if variant:
        products = products.filter(pk__in=Product.objects.filter(variant).values("pk"))
    products = with_popularity(products.for_cards())
    low, high = money(get.get("min")), money(get.get("max"))
    if low is not None:
        products = products.filter(final_price__gte=low)
    if high is not None:
        products = products.filter(final_price__lte=high)
    sort = get.get("sort") if get.get("sort") in SORTS else default_sort
    page = Paginator(products.order_by(*SORTS[sort][1]), 12).get_page(get.get("page"))
    ids = base.order_by().values("pk")
    return render(request, "catalog/list.html", {
        "title": title, "intro": intro, "category": category, "children": children, "departments": departments,
        "page": page,
        "sorts": [(key, label) for key, (label, _) in SORTS.items()], "sort": sort,
        "all_sizes": Size.objects.filter(productvariant__product__in=ids).distinct(),
        "all_colors": Color.objects.filter(productvariant__product__in=ids).distinct(),
        "chosen_sizes": sizes, "chosen_colors": colors,
        "filter_count": len(sizes) + len(colors) + sum(bool(get.get(k)) for k in (
            "min", "max", "stock", "sale", "new", "wholesale", "dropship", "verified")),
        "highest": base.aggregate(m=Max("price"))["m"], **extra,
    })


def category(request, slug):
    cat = get_object_or_404(Category, slug=slug, parent=None, is_active=True)
    products = Product.objects.visible().filter(Q(category=cat) | Q(category__parent=cat))
    return listing(request, products, cat.name, cat.description, cat)


def new_arrivals(request):
    return listing(request, Product.objects.visible().filter(is_new_arrival=True), "New Arrivals",
                   "The latest pieces, just in.")


def best_sellers(request):
    return listing(request, Product.objects.visible().filter(is_bestseller=True), "Best Sellers",
                   "The pieces our customers return to.")


def popular(request):
    return listing(request, Product.objects.visible(), "Popular Products", "What customers are ordering and saving.",
                   default_sort="popular")


def sale(request):
    return listing(request, Product.objects.visible().on_sale(), "Sale", "Selected pieces at a reduced price.")


def wholesale(request):
    return listing(request, Product.objects.visible().wholesale(), "Wholesale",
                   "Products with a minimum order quantity or lower prices for larger orders.")


def dropshipping(request):
    return listing(request, Product.objects.visible().filter(dropshipping=True), "Dropshipping",
                   "Products we ship single orders of straight to your customer.")


def collection(request, slug):
    col = get_object_or_404(Collection, slug=slug)
    return listing(request, Product.objects.visible().filter(collections=col), col.name, col.description)


def find_products(term):
    products = Product.objects.visible()
    for word in term.split()[:6]:
        products = products.filter(
            Q(name__icontains=word) | Q(description__icontains=word) | Q(sku__icontains=word)
            | Q(category__name__icontains=word) | Q(category__parent__name__icontains=word)
            | Q(pk__in=Product.objects.filter(variants__color__name__icontains=word).values("pk")))
    return products if term else products.none()


def suggest(request):
    """Small result list shown under the search box while typing."""
    term = request.GET.get("q", "").strip()[:80]
    found = find_products(term) if len(term) > 1 else Product.objects.none()
    if dept := request.GET.get("cat"):
        found = found.filter(Q(category__slug=dept) | Q(category__parent__slug=dept))
    return render(request, "catalog/_suggest.html", {"term": term, "products": found.for_cards()[:5]})


def search(request):
    term = request.GET.get("q", "").strip()[:80]
    products = find_products(term)
    return listing(request, products, f"Results for “{term}”" if term else "Search", search_term=term,
                   is_search=True)


def has_received(user, product):
    return OrderItem.objects.filter(order__user=user, order__status=Order.Status.DELIVERED, product=product).exists()


def days_range(text):
    """'1-2 working days' -> (1, 2); None when the text has no numbers."""
    numbers = [int(n) for n in re.findall(r"\d+", text or "")][:2]
    return (numbers[0], numbers[-1]) if numbers else None


def product_context(product):
    """What the buy form needs: options, per-option stock, price and photo, and the price tiers."""
    variants = list(product.variants.all())
    from apps.marketing.models import Promotion, PromotionItem
    flash = (PromotionItem.objects.filter(product=product, promotion__is_flash=True,
                                          promotion__status=Promotion.Status.RUNNING)
             .values_list("promotion__ends_at", flat=True).first()) if product.discount_price is not None else None
    data = [{"id": v.pk, "o": dict(v.options), "stock": v.stock, "adj": str(v.price_adjustment),
             "sku": v.sku, "img": thumb(v.image.image, 1400) if v.image_id and v.image.image else ""}
            for v in variants]
    tiers = [[product.moq, str(product.current_price)]] + [
        [t.min_quantity, str(t.price)] for t in product.tiers if t.min_quantity > product.moq]
    groups = product.option_groups()
    # A product with one plain option needs no picker.
    if len(variants) == 1 and not variants[0].options:
        groups = []
    return {
        "product": product, "in_stock": product.stock > 0, "flash_ends": flash, "option_groups": groups,
        "variants_json": json.dumps(data, separators=(",", ":")),
        "tiers_json": json.dumps(tiers, separators=(",", ":")),
    }


def delivery_rows(product):
    """[(method, days text, cost or None, note, (earliest, latest) or None)] for the shipping box."""
    rows = []
    for option in product.shipping_options.all():
        rows.append((option.get_method_display(), f"{option.days_min}-{option.days_max} days", option.cost,
                     option.note, option.window))
    if not rows and product.origin == "BD":
        # The store's own courier rates (the ones checkout charges) when the product has no shipping options.
        delivery = site()["DELIVERY"]
        for label, cost, days in (("Inside Dhaka", delivery["inside_dhaka"], delivery["inside_dhaka_days"]),
                                  ("Outside Dhaka", delivery["outside_dhaka"], delivery["outside_dhaka_days"])):
            span = days_range(days)
            rows.append((label, days, cost, "", product.delivery_window(*span) if span else None))
    return rows


RECENT_KEEP = 12


def remember_viewed(request, product):
    """Browsing history for the homepage: the last products this visitor opened, newest first."""
    recent = [pk for pk in request.session.get("recent", []) if isinstance(pk, int) and pk != product.pk]
    request.session["recent"] = [product.pk] + recent[:RECENT_KEEP - 1]


def product(request, slug):
    from apps.marketplace.selectors import with_sold
    item = get_object_or_404(with_sold(Product.objects.visible().for_cards()).prefetch_related(
        "specs", "certificates", "shipping_options", "variants__image"), slug=slug)
    remember_viewed(request, item)
    related = Product.objects.visible().for_cards().exclude(pk=item.pk)
    main = item.main_category
    user = request.user
    reviewed = user.is_authenticated and item.reviews.filter(user=user).exists()
    specs = list(item.specs.all())
    first = {}
    for n, spec in enumerate(specs):
        first.setdefault(spec.group, n)
    specs.sort(key=lambda spec: first[spec.group])  # keeps each heading's rows together, in the order typed
    return render(request, "catalog/product.html", {
        **product_context(item), "specs": specs, "spec_groups": any(s.group for s in specs),
        "delivery": delivery_rows(item),
        "related": related.filter(Q(category=main) | Q(category__parent=main))[:6],
        "reviews": item.reviews.filter(is_approved=True).select_related("user")[:30],
        "rating": item.rating_summary(), "reviewed": reviewed,
        "review_form": ReviewForm() if user.is_authenticated and not reviewed and has_received(user, item) else None,
    })


def quick_view(request, slug):
    item = get_object_or_404(Product.objects.visible().for_cards(), slug=slug)
    return render(request, "catalog/_quick_view.html", product_context(item))


@require_POST
@login_required
def add_review(request, slug):
    item = get_object_or_404(Product.objects.visible(), slug=slug)
    form = ReviewForm(request.POST)
    if not has_received(request.user, item):
        messages.error(request, "You can review a product after your order has been delivered.")
    elif item.reviews.filter(user=request.user).exists():
        messages.info(request, "You have already reviewed this product.")
    elif form.is_valid():
        form.instance.product, form.instance.user = item, request.user
        form.save()
        messages.success(request, "Thank you. Your review will appear once it has been approved.")
    else:
        messages.error(request, "Please choose a rating and write a short review.")
    return redirect(item)


class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    """Public read-only catalogue API, ready for a future mobile app."""
    serializer_class = ProductSerializer
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    lookup_field = "slug"

    def get_queryset(self):
        return Product.objects.visible().for_cards()
