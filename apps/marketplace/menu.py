"""The category menu (header flyout and homepage sidebar), built once and cached.

A category without its own photo shows a photo of one of its real products, or failing that an icon.
"""
from django.core.cache import cache
from django.db.models import Count, F
from django.db.models.signals import m2m_changed, post_delete, post_save

CACHE_KEY = "market:category-tree:v7"
FOR_YOU = 24

# "Shop by Category" on the homepage: every subcategory that has products and a picture (the main category itself
# when it has no subcategories), in the Order set in Dashboard > Categories. The owner can narrow it to chosen ones
# by ticking Trending. Names below are the labels of main categories; any other uses its Menu label.
CIRCLE_NAMES = {
    "footwear": "Shoes & Footwear",
    "accessories": "Bags & Travel",
    "watches-wearables": "Watches & Wearables",
    "mobile-phones-accessories": "Mobile Phones",
    "wireless-earbuds-headphones": "Wireless Earbuds",
    "bluetooth-speakers": "Bluetooth Speakers",
    "power-banks-chargers": "Power Banks",
    "smart-home-devices": "Smart Home Devices",
    "gaming-accessories": "Gaming Accessories",
    "cameras-photography": "Cameras",
    "drones-rc-gadgets": "Drones",
    "computer-accessories": "Computer Accessories",
    "car-automotive-gadgets": "Car Gadgets",
    "kitchen-gadgets": "Kitchen Gadgets",
}

# First match wins, so the more specific words come first.
ICONS = [
    (("shoe", "footwear", "sandal", "boot", "trainer"), "footprints"),
    (("security", "cctv", "surveillance"), "cctv"),
    (("camera", "photo"), "camera"),
    (("drone", "rc "), "plane"),
    (("earbud", "headphone", "headset", "audio"), "headphones"),
    (("speaker",), "speaker"),
    (("power bank", "charger", "battery"), "battery-charging"),
    (("lighting", "lamp", "bulb", "led "), "lightbulb"),
    (("projector",), "projector"),
    (("gaming", "game", "console"), "gamepad-2"),
    (("kitchen", "cook"), "cooking-pot"),
    (("auto", "car ", "car&", "vehicle", "motor"), "car"),
    (("luggage", "bag", "case", "wallet"), "luggage"),
    (("travel",), "globe"),
    (("smart home", "home automation"), "house"),
    (("phone", "mobile"), "smartphone"),
    (("computer", "laptop"), "laptop"),
    (("innovat", "new idea"), "sparkles"),
    (("watch", "wearable"), "watch"),
    (("electronic", "gadget"), "zap"),
    (("home", "garden", "furniture"), "sofa"),
    (("beauty", "personal care", "cosmetic"), "sparkles"),
    (("sport", "fitness", "outdoor"), "dumbbell"),
    (("jewel", "watch", "ring", "necklace"), "gem"),
    (("luggage", "bag", "case", "wallet"), "luggage"),
    (("packag", "print"), "package"),
    (("auto", "car", "vehicle", "motor"), "car"),
    (("toy", "baby", "kid", "child"), "baby"),
    (("machin", "industr", "tool", "equipment"), "factory"),
    (("apparel", "fashion", "cloth", "wear", "women", "men", "shirt", "dress"), "shirt"),
    (("accessor",), "watch"),
]


def icon_for(name):
    lowered = name.lower()
    for words, icon in ICONS:
        if any(w in lowered for w in words):
            return icon
    return "layers"


def _photo_by_category():
    """{category id: a product photo} using each category's newest featured product that has a photo."""
    from django.db.models.fields.files import ImageFieldFile
    from apps.catalog.models import Product, ProductImage
    visible = Product.objects.visible().values("pk")
    found = {}
    rows = (ProductImage.objects.filter(product__in=visible, order__lt=1000)
            .order_by("product__category", "-product__is_featured", "-product__created_at", "order", "id")
            .values_list("product__category", "image"))
    for category_id, image in rows.iterator():
        if category_id not in found:
            found[category_id] = image
    field = ProductImage._meta.get_field("image")
    return {pk: ImageFieldFile(None, field, name) for pk, name in found.items()}


STYLE_LINKS = (("sandals", "Sandals"), ("sneakers", "Sneakers"), ("formal", "Formal"))


def style_links(departments):
    """The style families that are not already a department of their own (Sneakers is one since 2026-12)."""
    return [(style, name) for style, name in STYLE_LINKS if name not in departments]


def style_tiles(used, departments=()):
    """Shop by Category tiles for the big style families in stock, each with the photo of one of its products
    (one that no other tile shows, when there is one)."""
    from django.urls import reverse
    from apps.catalog.models import Product
    from apps.core.templatetags.store import thumb
    shop, tiles = reverse("catalog:category", args=["footwear"]), []
    for style, name in style_links(departments):
        products = Product.objects.visible().footwear().filter(category__style=style).prefetch_related("images")
        photos = [p.primary_image.image for p in products[:12] if p.primary_image]
        if photos:
            photo = next((p for p in photos if p.name not in used), photos[0])
            used.add(photo.name)
            tiles.append({"name": name, "url": f"{shop}?style={style}", "tile": thumb(photo, 700)})
    return tiles


def quick_links(has_footwear, departments=()):
    """The compact bar after the departments: big style families, then new arrivals and offers. Only what has stock."""
    from django.urls import reverse
    from apps.catalog.models import Product
    visible = Product.objects.visible()
    links = []
    if has_footwear:
        used = set(visible.footwear().order_by().values_list("category__style", flat=True).distinct())
        shop = reverse("catalog:category", args=["footwear"])
        for style, name in style_links(departments):
            if style in used:
                links.append({"name": name, "url": f"{shop}?style={style}"})
    if visible.filter(is_new_arrival=True).exists():
        links.append({"name": "New Arrivals", "url": reverse("catalog:new")})
    return links


def build():
    """Only what customers can buy: departments and subcategories without a published product are left out."""
    from apps.catalog.models import Category, Collection, Product
    from apps.core.templatetags.store import thumb
    photos = _photo_by_category()
    visible = Product.objects.visible()
    counts = dict(visible.order_by().values_list("category").annotate(n=Count("pk")).values_list("category", "n"))
    tops = list(Category.objects.filter(parent=None, is_active=True).prefetch_related("children"))
    tree, picked, all_subs, departments, used = [], [], [], [], set()
    for top in tops:
        url = top.get_absolute_url()
        children = []
        for child in top.children.all():
            if not child.is_active or not counts.get(child.pk):
                continue
            source = child.image or photos.get(child.pk)
            entry = {"name": child.name, "url": f"{url}?sub={child.slug}", "image": thumb(source, 200) if source else "",
                     "tile": thumb(source, 400) if source else "", "department": top.label if top.needs_size else "",
                     "icon": "footprints" if top.needs_size else icon_for(child.name),
                     "count": counts[child.pk], "group": child.group}
            children.append(entry)
            if entry["image"]:
                all_subs.append(entry)
                if child.is_trending:
                    picked.append(entry)
        own = counts.get(top.pk, 0) + sum(c["count"] for c in children)
        if not own:
            continue
        source = top.image or photos.get(top.pk) or next(
            (photos[c.pk] for c in top.children.all() if c.is_active and c.pk in photos), None)
        groups = {}  # the "menu heading" of each subcategory, in menu order
        for child in children:
            groups.setdefault(child["group"], []).append(child)
        entry = {"pk": top.pk, "slug": top.slug, "name": top.name, "label": top.label, "url": url,
                 "icon": "footprints" if top.needs_size else icon_for(top.name), "footwear": top.needs_size,
                 "image": thumb(source, 200) if source else "", "tile": thumb(source, 400) if source else "",
                 "photo": thumb(source, 1000) if source else "", "count": own, "children": children, "department": "",
                 "groups": [{"heading": h, "items": items} for h, items in groups.items()]}
        tree.append(entry)
        if source and top.needs_size:
            used.add(source.name)
            departments.append({"name": top.label, "url": url, "tile": thumb(source, 700)})
        if source and (top.is_trending or not children):
            circle = {**entry, "name": CIRCLE_NAMES.get(top.slug, top.label)}
            (picked if top.is_trending else all_subs).append(circle)
    collections = [{"name": c.name, "url": c.get_absolute_url()} for c in Collection.objects.all()
                   if c.visible_products().exists()]
    # Shop by Category on the homepage: the owner's own choice (Trending), otherwise departments and big styles.
    labels = {t["label"] for t in tree}
    tiles = picked or (departments + style_tiles(used, labels) if departments else all_subs)
    return {"tree": tree, "tiles": tiles[:FOR_YOU], "for_you": (picked or all_subs)[:FOR_YOU], "collections": collections,
            "links": quick_links(any(t["footwear"] for t in tree), labels),
            "offers": visible.on_sale().filter(discount_price__lt=F("price")).exists()}


def category_menu():
    data = cache.get(CACHE_KEY)
    if data is None:
        data = build()
        cache.set(CACHE_KEY, data, 600)
    return data


def clear(**kwargs):
    cache.delete(CACHE_KEY)


def connect():
    from apps.catalog.models import Category, Collection, Product, ProductImage
    for model in (Collection.products.through, Collection.categories.through):
        m2m_changed.connect(clear, sender=model, dispatch_uid=f"market-menu-m2m-{model.__name__}")
    for model in (Category, Collection, Product, ProductImage):
        post_save.connect(clear, sender=model, dispatch_uid=f"market-menu-save-{model.__name__}")
        post_delete.connect(clear, sender=model, dispatch_uid=f"market-menu-delete-{model.__name__}")

