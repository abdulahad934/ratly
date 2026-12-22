import json
import re
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, ExpressionWrapper, F, FloatField, Max, OuterRef, Q, Subquery, Sum, When
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_POST
from rest_framework import permissions, viewsets

from apps.cart.models import WishlistItem
from apps.core.site import site
from apps.core.templatetags.store import thumb
from apps.orders.models import Order, OrderItem

from .forms import ReviewForm
from .models import (EU_SIZES, Brand, Category, Collection, Color, Product, ProductVariant, Review, Size, StyleFamily,
                     completed_purchases)
from .serializers import ProductSerializer

SORTS = {
    "newest": ("Newest", ["-created_at", "-id"]),
    "popular": ("Most popular", ["-popularity", "-is_featured", "-is_bestseller", "-id"]),
    "sold": ("Best selling", ["-sold", "-popularity", "-id"]),
    "rating": ("Customer rating", [F("review_average").desc(nulls_last=True), "-review_count", "-id"]),
    "discount": ("Biggest discount", [F("discount_share").desc(nulls_last=True), "-id"]),
    "price": ("Price: low to high", ["final_price", "id"]),
    "-price": ("Price: high to low", ["-final_price", "id"]),
    "name": ("Name: A to Z", ["name", "id"]),
}
RATINGS = ["4", "3", "2"]


def sorts_with_data(products):
    """The sort choices that mean something here: sales, ratings and discounts only once there are some."""
    from apps.marketplace.selectors import with_sold
    missing = set()
    if not with_sold(products).filter(sold__gt=0).exists():
        missing.add("sold")
        if not products.filter(pk__in=WishlistItem.objects.values("product")).exists():
            missing.add("popular")
    if not Review.objects.genuine().filter(product__in=products.order_by().values("pk")).exists():
        missing.add("rating")
    if not products.on_sale().exists():
        missing.add("discount")
    return [(key, label) for key, (label, _order) in SORTS.items() if key not in missing]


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


def in_department(slug):
    return Q(category__slug=slug) | Q(category__parent__slug=slug)


# What a listing keeps when the shopper clears the filters: the search, the department or subcategory and the sort.
KEPT = ("q", "cat", "sub", "sort")


def active_filters(request, chosen):
    """The filters in use, in the order of the filter panel, each with a link that removes only that one.

    chosen: (parameter, value, label) for every value in use."""
    get = request.GET

    def link(query):
        query.pop("page", None)
        return f"{request.path}?{query.urlencode()}" if query else request.path

    chips = []
    for key, value, label in chosen:
        query = get.copy()
        if value is None:
            for name in key.split():
                query.pop(name, None)
        else:
            query.setlist(key, [v for v in query.getlist(key) if v != value])
        chips.append({"label": label, "url": link(query)})
    kept = get.copy()
    for key in list(kept):
        if key not in KEPT:
            del kept[key]
    return chips, link(kept)


def listing(request, products, title, intro="", category=None, default_sort="newest", **extra):
    """Shared product listing with filters, sorting and pages."""
    from apps.marketing.services import catch_up
    from apps.marketplace.selectors import with_sold
    catch_up()
    get = request.GET
    base = products
    stocked = set()  # departments and subcategories with a published product on this page
    for own, parent in base.order_by().values_list("category__slug", "category__parent__slug").distinct():
        stocked.update((own, parent))
    current = category.children.filter(slug=get["sub"], is_active=True).first() if category and get.get("sub") else None
    children = [c for c in category.children.filter(is_active=True)
                if c.slug in stocked or c == current] if category else []
    departments = [] if category else [c for c in Category.objects.filter(parent=None, is_active=True)
                                       if c.slug in stocked or c.slug == get.get("cat")]
    if not category and (dept := get.get("cat")):
        products = products.filter(in_department(dept))
    if get.get("sale"):
        products = products.on_sale()
    if get.get("new"):
        products = products.filter(is_new_arrival=True)
    if get.get("wholesale"):
        products = products.wholesale()
    if get.get("dropship"):
        products = products.filter(dropshipping=True)
    if slug := get.get("sub"):
        products = products.filter(category__slug=slug)
    styles = [s for s in get.getlist("style") if s in StyleFamily.values]
    materials = [m for m in get.getlist("material") if m in Product.Material.values]
    cuts = [c for c in get.getlist("cut") if c in Product.Cut.values]
    brands = [b for b in get.getlist("brand") if b.isdecimal()]
    if styles:
        products = products.filter(category__style__in=styles)
    if materials:
        products = products.filter(upper_material__in=materials)
    if brands:
        products = products.filter(brand__in=brands)
    if cuts:
        products = products.filter(cut__in=cuts)
    # Size, colour and stock must match on one and the same option, and that option must be in stock.
    sizes = [s for s in get.getlist("size") if s.isdecimal()]
    colors = [c for c in get.getlist("color") if c.isdecimal()]
    if sizes or colors or get.get("stock"):
        variant = Q(inventory__quantity__gt=0)
        if sizes:
            variant &= Q(size__in=sizes)
        if colors:
            variant &= Q(color__in=colors)
        products = products.filter(pk__in=ProductVariant.objects.filter(variant).values("product"))
    products = with_sold(with_popularity(products.for_cards())).annotate(discount_share=ExpressionWrapper(
        (F("price") - F("final_price")) * 1.0 / F("price"), output_field=FloatField()))
    low, high = money(get.get("min")), money(get.get("max"))
    if low is not None:
        products = products.filter(final_price__gte=low)
    if high is not None:
        products = products.filter(final_price__lte=high)
    rating = get.get("rating") if get.get("rating") in RATINGS else ""
    if rating:
        products = products.filter(review_average__gte=int(rating))
    sort = get.get("sort") if get.get("sort") in SORTS else default_sort
    page = Paginator(products.order_by(*SORTS[sort][1]), 12).get_page(get.get("page"))
    ids = base.order_by().values("pk")
    facts = list(base.order_by().values_list("category__style", "upper_material", "cut").distinct())
    used_styles, used_materials, used_cuts = ({row[n] for row in facts} for n in (0, 1, 2))
    sorts = sorts_with_data(base)
    if sort not in dict(sorts):
        sorts.append((sort, SORTS[sort][0]))
    if current:
        title, intro = current.name, current.description
    # Footwear: always EU 37 to 44, the ones nobody here has in stock shown as unavailable. Other products: their sizes.
    stocked = set(Size.objects.filter(productvariant__product__in=ids, productvariant__inventory__quantity__gt=0)
                  .values_list("pk", flat=True))
    if Product.objects.filter(pk__in=ids).footwear().exists():
        all_sizes = sorted(Size.objects.filter(name__in=EU_SIZES), key=lambda s: int(s.name))
    else:
        all_sizes = list(Size.objects.filter(productvariant__product__in=ids).distinct())
        stocked |= {s.pk for s in all_sizes}
    all_colors = Color.objects.filter(productvariant__product__in=ids).distinct()
    all_brands = Brand.objects.filter(products__in=ids).distinct()
    chosen = [(key, None, label) for key, label in (("new", "New in"), ("sale", "On offer"), ("stock", "In stock only"),
                                                    ("wholesale", "Wholesale"), ("dropship", "Dropshipping"))
              if get.get(key)]
    if low is not None or high is not None:
        from apps.core.templatetags.store import bdt
        label = (f"{bdt(low)} to {bdt(high)}" if low is not None and high is not None
                 else f"From {bdt(low)}" if low is not None else f"Up to {bdt(high)}")
        chosen.append(("min max", None, f"Price: {label}"))
    named = dict(StyleFamily.choices)
    chosen += [("style", v, named[v]) for v in styles]
    names = dict(Size.objects.filter(pk__in=sizes).values_list("pk", "name"))
    chosen += [("size", v, f"EU {names[int(v)]}") for v in sizes if int(v) in names]
    names = dict(Color.objects.filter(pk__in=colors).values_list("pk", "name"))
    chosen += [("color", v, names[int(v)]) for v in colors if int(v) in names]
    names = dict(Brand.objects.filter(pk__in=brands).values_list("pk", "name"))
    chosen += [("brand", v, names[int(v)]) for v in brands if int(v) in names]
    named = dict(Product.Cut.choices)
    chosen += [("cut", v, named[v]) for v in cuts]
    named = dict(Product.Material.choices)
    chosen += [("material", v, named[v]) for v in materials]
    if rating:
        chosen.append(("rating", None, f"{rating} stars and up"))
    chips, clear_url = active_filters(request, chosen)
    return render(request, "catalog/list.html", {
        "title": title, "intro": intro, "category": category, "current": current, "children": children,
        "departments": departments, "page": page, "sorts": sorts, "sort": sort,
        "all_sizes": all_sizes, "stocked_sizes": stocked, "all_colors": all_colors, "all_brands": all_brands,
        "active_filters": chips, "clear_url": clear_url,
        "all_styles": [c for c in StyleFamily.choices if c[0] in used_styles],
        "all_materials": [c for c in Product.Material.choices if c[0] in used_materials],
        "all_cuts": [c for c in Product.Cut.choices if c[0] in used_cuts],  # only once products have a height
        "has_ratings": "rating" in dict(sorts),
        "chosen_sizes": sizes, "chosen_colors": colors, "chosen_brands": brands, "chosen_styles": styles,
        "chosen_materials": materials, "chosen_cuts": cuts, "chosen_rating": rating, "ratings": RATINGS,
        "filter_count": sum(map(len, (sizes, colors, brands, styles, materials, cuts))) + bool(rating) + sum(
            bool(get.get(k)) for k in ("min", "max", "stock", "sale", "new", "wholesale", "dropship")),
        "highest": base.aggregate(m=Max("price"))["m"], **extra,
    })


# The single Shoes & Footwear department of the earlier shop. Its links still work: the department shows every
# shoe, and its subcategories lead to the matching styles.
OLD_FOOTWEAR = "footwear"
OLD_STYLES = {"heels": ["heels"], "boots": ["boots"], "flats-sandals": ["sandals", "flats"],
              "formal-shoes": ["formal"], "trainers": ["sneakers"]}


def category(request, slug):
    cat = Category.objects.filter(slug=slug, parent=None, is_active=True).first()
    if cat is None and slug == OLD_FOOTWEAR and Category.objects.filter(needs_size=True, is_active=True).exists():
        if styles := OLD_STYLES.get(request.GET.get("sub")):
            return redirect(f"{request.path}?{urlencode({'style': styles}, doseq=True)}")
        chosen = request.GET.getlist("style")
        title = dict(StyleFamily.choices).get(chosen[0]) if len(chosen) == 1 else None  # Shop Sandals: "Sandals & Slides"
        return listing(request, Product.objects.visible().footwear(), title or "All footwear")
    if cat is None:
        raise Http404
    products = Q(category=cat) | Q(category__parent=cat)
    styles = set(cat.children.filter(is_active=True).values_list("style", flat=True))
    if cat.needs_size and len(styles) == 1 and "" not in styles:
        # A department of one style family (Sneakers) is that family's full catalogue: its sneakers in Men or
        # Women too.
        products |= Q(category__style__in=styles)
    products = Product.objects.visible().filter(products)
    return listing(request, products, cat.name, cat.description, cat, seo=cat)


def new_arrivals(request):
    return listing(request, Product.objects.visible().filter(is_new_arrival=True), "New Arrivals",
                   "The latest styles, just in.")


def best_sellers(request):
    """Counted from real orders, never from a tick box."""
    from apps.marketplace.selectors import with_sold
    sold = with_sold(Product.objects.visible()).filter(sold__gt=0).values("pk")
    return listing(request, Product.objects.visible().filter(pk__in=sold), "Best Sellers",
                   "What customers have ordered most.", default_sort="sold")


def popular(request):
    return listing(request, Product.objects.visible(), "Popular Products", "What customers are ordering and saving.",
                   default_sort="popular")


def sale(request):
    return listing(request, Product.objects.visible().on_sale(), "Offers", "Styles at a reduced price.")


def wholesale(request):
    return listing(request, Product.objects.visible().wholesale(), "Wholesale",
                   "Products with a minimum order quantity or lower prices for larger orders.")


def dropshipping(request):
    return listing(request, Product.objects.visible().filter(dropshipping=True), "Dropshipping",
                   "Products we ship single orders of straight to your customer.")


def collection(request, slug):
    col = get_object_or_404(Collection, slug=slug)
    return listing(request, col.visible_products(), col.name, col.description, seo=col)


DEPARTMENT_WORDS = {"men": "men", "mens": "men", "man": "men", "women": "women", "womens": "women", "woman": "women",
                    "ladies": "women", "kids": "kids", "kid": "kids", "children": "kids", "unisex": "unisex"}
EVERY_SHOE = {"shoe", "footwear", "and", "for", "&"}  # true of everything in the shop, so they filter nothing out


def find_products(term):
    products = Product.objects.visible()
    if not term:
        return products.none()
    departments = set(Category.objects.filter(parent=None, is_active=True, needs_size=True).values_list("slug", flat=True))
    for word in term.lower().replace("\u2019", "'").split()[:6]:
        word = word.removesuffix("'s").rstrip("'") or word
        department = DEPARTMENT_WORDS.get(word)
        if department in departments:  # "men" must not find Women
            products = products.filter(in_department(department))
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]  # "boots" also finds a Boot
        if departments and word in EVERY_SHOE:
            continue
        styles = [value for value, label in StyleFamily.choices if word in label.lower()]
        materials = [value for value, label in Product.Material.choices if word in label.lower()]
        products = products.filter(
            Q(name__icontains=word) | Q(description__icontains=word) | Q(sku__icontains=word)
            | Q(style__icontains=word) | Q(brand__name__icontains=word)
            | Q(category__name__icontains=word) | Q(category__parent__name__icontains=word)
            | Q(category__style__in=styles) | Q(upper_material__in=materials)
            | Q(pk__in=Product.objects.filter(variants__color__name__icontains=word).values("pk")))
    return products


def suggest(request):
    """Small result list shown under the search box while typing."""
    term = request.GET.get("q", "").strip()[:80]
    found = find_products(term) if len(term) > 1 else Product.objects.none()
    if dept := request.GET.get("cat"):
        found = found.filter(in_department(dept))
    return render(request, "catalog/_suggest.html", {"term": term, "products": found.for_cards()[:5]})


def search(request):
    term = request.GET.get("q", "").strip()[:80]
    products = find_products(term)
    return listing(request, products, f"Results for “{term}”" if term else "Search", search_term=term,
                   is_search=True)


def has_received(user, product):
    return completed_purchases().filter(order__user=user, product=product).exists()


def review_states(user, products):
    """{product id: "can" | "pending" | "published"} for a signed-in customer: "can" when a delivered order of
    theirs holds the product (kept, not returned) and they have not reviewed it yet; otherwise the state of their
    review. Products they cannot review are left out."""
    if not user.is_authenticated:
        return {}
    ids = {p.pk for p in products}
    states = {pk: "published" if approved else "pending" for pk, approved in
              Review.objects.filter(user=user, product__in=ids).values_list("product", "is_approved")}
    bought = set(completed_purchases().filter(order__user=user, product__in=ids).values_list("product", flat=True))
    return {**{pk: "can" for pk in bought if pk not in states}, **states}


def days_range(text):
    """'1-2 working days' -> (1, 2); None when the text has no numbers."""
    numbers = [int(n) for n in re.findall(r"\d+", text or "")][:2]
    return (numbers[0], numbers[-1]) if numbers else None


def product_context(product, variants=None):
    """What the buy form needs: options, per-option stock, price and photo, and the price tiers.
    variants: only these of the product's options (the size picker of the product cards); by default the ones sold
    online (footwear in EU 37 to 44)."""
    variants = product.sold_variants() if variants is None else variants
    from apps.marketing.models import Promotion, PromotionItem
    flash = (PromotionItem.objects.filter(product=product, promotion__is_flash=True,
                                          promotion__status=Promotion.Status.RUNNING)
             .values_list("promotion__ends_at", flat=True).first()) if product.discount_price is not None else None
    unsized = {v.pk for v in variants if product.needs_size and not v.size_id}  # footwear without a size is not sold
    data = [{"id": v.pk, "o": dict(v.options), "stock": 0 if v.pk in unsized else v.stock, "adj": str(v.price_adjustment),
             "sku": v.sku, "img": thumb(v.image.image, 1400) if v.image_id and v.image.image else ""}
            for v in variants]
    tiers = [[product.moq, str(product.current_price)]] + [
        [t.min_quantity, str(t.price)] for t in product.tiers if t.min_quantity > product.moq]
    groups = product.option_groups(variants)
    # A product with one plain option needs no picker.
    if len(variants) == 1 and not variants[0].options:
        groups = []
    return {
        "product": product, "variants": variants, "in_stock": any(v["stock"] > 0 for v in data), "sizes_missing": len(unsized) == len(variants) > 0, "flash_ends": flash, "option_groups": groups,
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
    from apps.marketing.services import catch_up
    from apps.marketplace.selectors import with_sold
    catch_up()
    item = get_object_or_404(with_sold(Product.objects.visible().for_cards()).prefetch_related(
        "specs", "certificates", "shipping_options", "variants__image"), slug=slug)
    remember_viewed(request, item)
    related = Product.objects.visible().for_cards().exclude(pk=item.pk)
    main = item.main_category
    user = request.user
    specs = list(item.specs.all())
    first = {}
    for n, spec in enumerate(specs):
        first.setdefault(spec.group, n)
    specs.sort(key=lambda spec: first[spec.group])  # keeps each heading's rows together, in the order typed
    return render(request, "catalog/product.html", {
        **product_context(item), "specs": specs, "spec_groups": any(s.group for s in specs),
        "delivery": delivery_rows(item),
        "related": related.filter(Q(category=main) | Q(category__parent=main)).annotate(near=Case(
            When(category=item.category_id, then=0),
            When(category__style=item.category.style or "-", then=1), default=2)).order_by("near", "-created_at", "-id")[:4],
        "chart": item.chart(), "facts": item.facts,
        "reviews": item.reviews.genuine().select_related("user")[:30],
        "rating": item.rating_summary(), "review_state": review_states(user, [item]).get(item.pk),
    })


def quick_view(request, slug):
    item = get_object_or_404(Product.objects.visible().for_cards(), slug=slug)
    return render(request, "catalog/_quick_view.html", product_context(item))


def size_picker(request, slug):
    """Add to Cart and Buy Now on a product card: EU 37 to 44 of this product, with the stock as it is now."""
    item = get_object_or_404(Product.objects.visible().for_cards(), slug=slug)
    variants = [v for v in item.sold_variants() if v.size_id or not item.needs_size]
    context = product_context(item, variants)
    # A choice with one answer that every option shares (a single colour) is not asked.
    context["option_groups"] = [
        (name, values) for name, values in context["option_groups"]
        if name == "Size" or len(values) > 1 or not all(name in dict(v.options) for v in variants)]
    context["variant"] = variants[0] if len(variants) == 1 and not context["option_groups"] else None
    context["sold_out"] = any(v.stock < 1 for v in variants)
    context["buying"] = request.GET.get("do") == "buy"
    return render(request, "catalog/_size_picker.html", context)


@require_POST
@login_required
def add_review(request, slug):
    """The one review form, opened from My Orders and from the product's Reviews tab. The server decides: only a
    customer whose own delivered order holds this product, once per product; staff approve before it is published."""
    item = get_object_or_404(Product.objects.visible(), slug=slug)
    form = ReviewForm(request.POST)
    if not has_received(request.user, item):
        messages.error(request, "You can review a product after your order has been delivered.")
    elif item.reviews.filter(user=request.user).exists():
        messages.info(request, "You have already reviewed this product.")
    elif form.is_valid():
        form.instance.product, form.instance.user = item, request.user
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:  # the same review sent twice at once
            messages.info(request, "You have already reviewed this product.")
        else:
            messages.success(request, "Thank you. Your review is waiting for approval and will appear once it has "
                                      "been checked.")
    else:
        messages.error(request, "Please choose a star rating and write a short review.")
    back = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(back, {request.get_host()}, require_https=request.is_secure()):
        return redirect(back)
    return redirect(item.get_absolute_url() + "#reviews")


class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    """Public read-only catalogue API, ready for a future mobile app."""
    serializer_class = ProductSerializer
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    lookup_field = "slug"

    def get_queryset(self):
        return Product.objects.visible().for_cards()
