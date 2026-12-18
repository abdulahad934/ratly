"""Product queries for the marketplace pages."""
from django.core.paginator import Paginator
from django.db.models import F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce

from apps.catalog.models import Product

GRID_PAGE = 24  # divides evenly into 6, 4, 3 and 2 columns
DEALS_SIZE = 12
NEWEST_FIRST = ("-is_featured", "-created_at", "-id")  # -id last, so pages never overlap or skip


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
    return Product.objects.visible().on_sale().filter(discount_price__lt=F("price")).order_by(*NEWEST_FIRST)


def deals():
    return list(deals_query().for_cards()[:DEALS_SIZE])


def grid_page(number, skip_deals=None):
    """The homepage catalogue: every published product, featured first, then the newest, a page at a time.

    While the Deals section is on, the products it shows are left out here, so no card appears twice.
    """
    if skip_deals is None:
        from apps.core.site import site
        skip_deals = "shop_deals" in site()["HOME_SECTIONS"]
    products = Product.objects.visible().for_cards().order_by(*NEWEST_FIRST)
    if skip_deals:
        products = products.exclude(pk__in=list(deals_query().values_list("pk", flat=True)[:DEALS_SIZE]))
    return Paginator(products, GRID_PAGE).get_page(number)


# Shortcut strip: collections and departments are shown only when they have published products.
SHORTCUT_DEPARTMENTS = [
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
        items.append({"title": "Deals", "note": "Real price drops", "url": reverse("catalog:sale"), "icon": "badge-percent"})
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
