"""Product queries for the marketplace pages."""
from django.core.paginator import Paginator
from django.db.models import Case, F, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce

from apps.catalog.models import Product

GRID_PAGE = 4  # More Products: one row on a computer, two on a phone, for every press of Load more
DEALS_SIZE = 12
NEWEST_FIRST = ("-is_featured", "-created_at", "-id")  # -id last, so pages never overlap or skip
# New Arrivals and Offers: newly published products first, then the ones given a position in the dashboard.
SLIDER_ORDER = (F("slider_order").asc(nulls_first=True), "-created_at", "-id")


def with_sold(products):
    """Units actually sold: orders that were cancelled, returned or never paid are not counted."""
    from apps.orders.models import Order, OrderItem
    sold = OrderItem.objects.filter(product=OuterRef("pk")).exclude(
        order__status__in=[Order.Status.CANCELLED, Order.Status.RETURNED, Order.Status.AWAITING_PAYMENT],
    ).order_by().values("product").annotate(n=Sum("quantity")).values("n")
    return products.annotate(sold=Coalesce(Subquery(sold), 0))


# Homepage rows. Shoes, bags and classic watches stay in the shop but are left out of the homepage, which shows
# gadgets and electronics only. A row whose departments are missing, switched off or empty is not shown.
NOT_GADGETS = ["footwear", "accessories", "watches"]  # Shoes & Footwear, Bags & Travel Accessories, classic Watches
GADGET_ROWS = {
    "market_mobile": (["mobile-phones-accessories"], "Popular mobile accessories"),
    "market_watches": (["watches-wearables"], "Smart watches & wearables"),
    "market_computers": (["computer-accessories", "gaming-accessories"], "Computers & gaming gadgets"),
    "market_smarthome": (["smart-home-devices", "security-cameras", "led-lighting"], "Smart home devices"),
    "market_audio": (["wireless-earbuds-headphones", "bluetooth-speakers"], "Audio & Bluetooth products"),
    "market_power": (["power-banks-chargers"], "Power banks & chargers"),
    "market_travel": (["travel-gadgets", "innovative-consumer-products"], "Travel & innovative gadgets"),
}
OTHER_ROWS = {  # switched off by default in Dashboard > Homepage
    "market_shoes": (["footwear"], "Popular shoes & footwear"),
    "market_bags": (["accessories"], "Bags & travel accessories"),
}
ROW_SIZE = 10


def in_departments(products, slugs):
    return products.filter(Q(category__slug__in=slugs) | Q(category__parent__slug__in=slugs))


def gadgets(products):
    """Everything outside shoes, bags and classic watches: the electronics and consumer-product departments."""
    return products.exclude(Q(category__slug__in=NOT_GADGETS) | Q(category__parent__slug__in=NOT_GADGETS))


def has_gadgets():
    return gadgets(Product.objects.visible()).exists()


def deals_query():
    """Published products with a genuine sale price (lower than the normal price)."""
    return Product.objects.visible().on_sale().filter(discount_price__lt=F("price")).order_by(*SLIDER_ORDER)


def new_query():
    return Product.objects.visible().footwear().filter(is_new_arrival=True).order_by(*SLIDER_ORDER)


def row_settings(key):
    """The staff settings of a homepage product row (Banners & Sliders), or None before any exist."""
    from apps.core.models import ProductRow
    return ProductRow.objects.filter(key=key).prefetch_related("items").first()


def pick(query, row, size):
    """The products of a row: every eligible one in the usual order, or, when staff chose them, only the chosen ones
    that are still eligible, in the staff's order. Eligibility is always the row's own query."""
    from apps.core.models import ProductRow
    if row is None or row.mode != ProductRow.Mode.CHOSEN:
        return list(query[:size])
    ids = [item.product_id for item in row.items.all()]
    found = {p.pk: p for p in query.filter(pk__in=ids)}
    return [found[pk] for pk in ids if pk in found][:size]


def row_pace(row):
    """Milliseconds between automatic moves; 0 when staff switched the movement off."""
    if row is None:
        return 5000
    return row.interval * 1000 if row.autoplay else 0


def in_sliders(sections):
    """The products the New Arrivals and Offers sliders show."""
    ids = set()
    if "shop_new" in sections:
        ids.update(p.pk for p in pick(new_query().only("pk"), row_settings("shop_new"), SHOE_ROW_SIZE))
    if "shop_deals" in sections:
        ids.update(p.pk for p in pick(deals_query().only("pk"), row_settings("shop_deals"), DEALS_SIZE))
    return ids


def shop_sizes():
    """Shop by Size: [(EU size, its id, or None while nobody can buy it)] for EU 37 to 44. Empty without any in stock."""
    from apps.catalog.models import EU_SIZES, ProductVariant, Size
    stocked = ProductVariant.objects.filter(product__in=Product.objects.visible().footwear().order_by().values("pk"),
                                            inventory__quantity__gt=0, size__name__in=EU_SIZES)
    ids = dict(Size.objects.filter(pk__in=stocked.order_by().values("size")).values_list("name", "pk"))
    return [(name, ids.get(name)) for name in EU_SIZES] if ids else []


COLLECTION_PHOTOS = 8


def collections(tree, preview=False):
    """Shop Collections: one tile per footwear department, in the staff's order (Banners & Sliders > Shop Collections).
    A tile shows its own photos when staff added some, otherwise the photos of its department's newest products, one
    per product. preview: the staff preview, which also shows hidden tiles and hidden photos."""
    from apps.core.models import Showcase
    settings = {t.key: t for t in Showcase.objects.prefetch_related("photos")}
    tiles = []
    for n, department in enumerate(tree):
        if not department["footwear"]:
            continue
        tile = settings.get(department["slug"])
        if tile and not tile.is_active and not preview:
            continue
        photos = [p for p in tile.photos.all() if p.is_active or preview] if tile else []
        if not photos:
            found = list(in_departments(Product.objects.visible(), [department["slug"]]).order_by(*NEWEST_FIRST)
                         .prefetch_related("images")[:COLLECTION_PHOTOS])
            photos = [p.primary_image for p in found if p.primary_image]
            if len(photos) == 1:  # a single product: its own photos take turns
                photos = next(p for p in found if p.primary_image).gallery
        if not (photos or department["slug"] in ("men", "women")):
            continue
        tiles.append({
            **department, "photos": photos, "setting": tile, "position": (tile.order if tile else 1000, n),
            "title": tile.title if tile else f"{department['label']} Collection",
            "subtitle": tile.subtitle if tile else "",
            "cta": (tile and tile.button_text) or f"Shop {department['label']}",
            "url": (tile and tile.link) or department["url"],
            "dark": tile.dark if tile else department["slug"] == "men",
            "pace": (tile.interval if tile else 5) * 1000,
            "draft": bool(tile and not tile.is_active)})
    return sorted(tiles, key=lambda t: t["position"])


def deals():
    return pick(deals_query().for_cards(), row_settings("shop_deals"), DEALS_SIZE)


def grid_page(number):
    """More Products: every published product once, a page at a time. The ones that are not in the sliders above
    come first (featured, then the newest), and the rest of the catalogue follows."""
    from apps.core.site import site
    above = in_sliders(site()["HOME_SECTIONS"])
    products = Product.objects.visible().for_cards().annotate(
        above=Case(When(pk__in=above, then=Value(1)), default=Value(0))).order_by("above", *NEWEST_FIRST)
    return Paginator(products, GRID_PAGE).get_page(number)


# Shortcut strip: collections and departments are shown only when they have published products.
SHORTCUT_DEPARTMENTS = [
    ("men", "Men", "footprints"),
    ("women", "Women", "footprints"),
    ("kids", "Kids", "footprints"),
    ("mobile-phones-accessories", "Mobile Accessories", "smartphone"),
    ("smart-home-devices", "Smart Home", "house"),
    ("wireless-earbuds-headphones", "Audio", "headphones"),
    ("power-banks-chargers", "Power Banks", "battery-charging"),
    ("footwear", "Shoes", "footprints"),
    ("accessories", "Bags & Travel", "luggage"),
    ("watches-wearables", "Watches & Wearables", "watch"),
]
SHORTCUTS = 6


def shortcuts(store):
    """[{title, note, url, icon}]: working collections first, then promises the store settings actually make."""
    from django.urls import reverse
    from apps.catalog.models import Category
    from apps.core.templatetags.store import bdt
    visible = Product.objects.visible()
    items = []
    if visible.filter(is_new_arrival=True).exists():
        items.append({"title": "New Arrivals", "note": "Just landed", "url": reverse("catalog:new"), "icon": "sparkles"})
    if deals_query().exists():
        items.append({"title": "Offers", "note": "Reduced prices", "url": reverse("catalog:sale"), "icon": "badge-percent"})
    stocked = set()
    for own, parent in visible.values_list("category__slug", "category__parent__slug").distinct():
        stocked.update(filter(None, (own, parent)))
    tops = {c.slug: c for c in Category.objects.filter(slug__in=[d[0] for d in SHORTCUT_DEPARTMENTS], is_active=True)}
    for slug, title, icon in SHORTCUT_DEPARTMENTS:
        if slug in tops and slug in stocked:
            items.append({"title": title, "note": "Shop now", "url": tops[slug].get_absolute_url(), "icon": icon})
    items = items[:SHORTCUTS - 1]
    delivery = store["DELIVERY"]
    if delivery["free_over"]:
        items.append({"title": "Free delivery", "note": f"On orders over {bdt(delivery['free_over'])}",
                      "url": reverse("core:delivery"), "icon": "truck"})
    if store["RETURN_DAYS"]:
        items.append({"title": f"{store['RETURN_DAYS']}-day returns", "note": "Easy return policy",
                      "url": reverse("core:returns"), "icon": "undo-2"})
    items.append({"title": "Cash on Delivery", "note": "Pay when it arrives", "url": reverse("core:delivery"),
                  "icon": "banknote"})
    return items[:SHORTCUTS]


def recently_viewed(request, limit=6, only_gadgets=False):
    ids = [pk for pk in request.session.get("recent", []) if isinstance(pk, int)][:limit]
    if not ids:
        return []
    products = Product.objects.visible().for_cards().filter(pk__in=ids)
    found = {p.pk: p for p in (gadgets(products) if only_gadgets else products)}
    return [found[pk] for pk in ids if pk in found]


def department_url(slugs):
    from apps.catalog.models import Category
    for slug in slugs:
        found = Category.objects.filter(slug=slug, is_active=True).first()
        if found:
            return found.get_absolute_url()
    return None


def home_rows(on):
    """{section key: {"title", "url", "products"}} for the product rows that are switched on.

    Every row is a real query over published gadgets: Trending only lists products customers actually ordered
    or saved, and a row with nothing in it is left out of the page.
    """
    from django.urls import reverse
    from apps.catalog.views import with_popularity
    base = with_sold(gadgets(Product.objects.visible()).for_cards())
    popular = with_popularity(base).order_by("-popularity", "-is_featured", "-created_at", "-id")
    newest = ("-created_at", "-id")
    specs = {
        "market_trending": ("Trending gadgets", reverse("catalog:popular"),
                            lambda: popular.filter(popularity__gt=0)),
        "market_new": ("New arrivals \u2013 Electronics", reverse("catalog:new"),
                       lambda: base.filter(is_new_arrival=True).order_by(*newest)),
        "market_featured": ("Featured gadgets", reverse("catalog:popular"),
                            lambda: base.filter(is_featured=True).order_by(*newest)),
        "market_wholesale": ("Wholesale deals", reverse("catalog:wholesale"),
                             lambda: base.wholesale().order_by(*newest)),
        "market_dropship": ("Dropshipping products", reverse("catalog:dropshipping"),
                            lambda: base.filter(dropshipping=True).order_by(*newest)),
        "market_electronics": ("Electronics & gadgets", department_url(["smart-gadgets-electronics"]),
                               lambda: popular),
    }
    for key, (slugs, title) in GADGET_ROWS.items():
        specs[key] = (title, department_url(slugs), lambda slugs=slugs: in_departments(popular, slugs))
    if on & set(OTHER_ROWS):
        everything = with_popularity(with_sold(Product.objects.visible().for_cards())).order_by(
            "-popularity", "-is_featured", "-created_at", "-id")
        for key, (slugs, title) in OTHER_ROWS.items():
            specs[key] = (title, department_url(slugs), lambda slugs=slugs: in_departments(everything, slugs))
    rows = {}
    for key, (title, url, query) in specs.items():
        if key in on:
            products = list(query()[:ROW_SIZE])
            if products:
                rows[key] = {"key": key, "title": title, "url": url, "products": products}
    return rows


# ---------- The footwear homepage ----------
SHOE_ROWS = {  # section: (title, department or None, style families)
    "shop_men": ("Men's Collection", "men", []),
    "shop_women": ("Women's Collection", "women", []),
    "shop_sandals": ("Sandals", None, ["sandals"]),
    "shop_sneakers": ("Sneakers & Sports Shoes", None, ["sneakers"]),
    "shop_formal": ("Formal Shoes", None, ["formal"]),
}
SHOE_ROW_SIZE = 12
LEAD_CARDS = 4  # a row of up to four products gets a photo panel beside them, so it is always full


def shoe_row(key, title, url, products):
    products = list(products[:SHOE_ROW_SIZE])
    if not products:
        return None
    row = {"key": key, "title": title, "url": url, "products": products, "count": len(products)}
    if len(products) <= LEAD_CARDS:
        # The photo of the last shoe shown, so the panel does not repeat the card right beside it.
        row["lead"] = next((p for p in reversed(row["products"]) if p.gallery), None)
    return row


def recommended(request, products):
    """Like what this visitor opened last: the same department and style first. Otherwise the featured products."""
    seen = recently_viewed(request)
    if seen:
        near = Q()
        for p in seen[:3]:
            near |= Q(category=p.category_id)
            main = Q(category=p.main_category.pk) | Q(category__parent=p.main_category.pk)
            near |= main & Q(category__style=p.category.style) if p.category.style else main
        found = list(products.filter(near).exclude(pk__in=[p.pk for p in seen])[:SHOE_ROW_SIZE])
        if found:
            return "Recommended for you", found
    return "Featured footwear", list(products.filter(is_featured=True)[:SHOE_ROW_SIZE])


def shoe_rows(request, on):
    """{section key: row}: every row is a real query, and a row with nothing in it is left out of the page."""
    from django.urls import reverse
    from apps.catalog.views import with_popularity
    base = with_sold(Product.objects.visible().footwear().for_cards())
    newest = base.order_by("-created_at", "-id")
    popular = with_popularity(base).order_by("-popularity", "-is_featured", "-created_at", "-id")
    every = reverse("catalog:category", args=["footwear"])
    rows = {}
    if "shop_new" in on:
        rows["shop_new"] = shoe_row("shop_new", "New Arrivals", reverse("catalog:new"),
                                    pick(base.filter(is_new_arrival=True).order_by(*SLIDER_ORDER),
                                         row_settings("shop_new"), SHOE_ROW_SIZE))
    if "shop_best" in on:
        rows["shop_best"] = shoe_row("shop_best", "Best Sellers", reverse("catalog:best"),
                                     base.filter(sold__gt=0).order_by("-sold", "-id"))
    for key, (title, department, styles) in SHOE_ROWS.items():
        if key not in on:
            continue
        found = in_departments(popular, [department]) if department else popular.filter(category__style__in=styles)
        url = reverse("catalog:category", args=[department]) if department else f"{every}?style={styles[0]}"
        rows[key] = shoe_row(key, title, url, found)
    if "shop_trending" in on:
        rows["shop_trending"] = shoe_row("shop_trending", "Trending", reverse("catalog:popular"),
                                         popular.filter(popularity__gt=0))
    if "shop_recommended" in on:
        title, found = recommended(request, newest)
        rows["shop_recommended"] = shoe_row("shop_recommended", title, every, found)
    return {key: row for key, row in rows.items() if row}
