"""The category menu (header flyout and homepage sidebar), built once and cached.

A category without its own photo shows a photo of one of its real products, or failing that an icon.
"""
from django.core.cache import cache
from django.db.models import Count
from django.db.models.signals import post_delete, post_save

CACHE_KEY = "market:category-tree:v4"
FOR_YOU = 16

# "Recommended categories" on the homepage: one row of main categories with a picture, in the Order set in
# Dashboard > Categories. The owner can narrow it to chosen ones by ticking Trending on main categories
# (subcategory ticks are left over from the earlier shop and are ignored here). Names below are the circle
# labels; any other category uses its Menu label.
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
    """{category id: a product image} using each category's newest featured product that has a photo."""
    from apps.catalog.models import Product, ProductImage
    from apps.core.templatetags.store import thumb
    visible = Product.objects.visible().values("pk")
    found = {}
    rows = (ProductImage.objects.filter(product__in=visible, order__lt=1000)
            .order_by("product__category", "-product__is_featured", "-product__created_at", "order", "id")
            .values_list("product__category", "image"))
    for category_id, image in rows.iterator():
        if category_id not in found:
            found[category_id] = image
    from django.db.models.fields.files import ImageFieldFile
    field = ProductImage._meta.get_field("image")
    return {pk: thumb(ImageFieldFile(None, field, name), 200) for pk, name in found.items()}


def build():
    from apps.catalog.models import Category, Product
    from apps.core.templatetags.store import thumb
    photos = _photo_by_category()
    visible = Product.objects.visible()
    counts = dict(visible.values_list("category").annotate(n=Count("pk")).values_list("category", "n"))
    tops = list(Category.objects.filter(parent=None, is_active=True).prefetch_related("children"))
    tree, picked = [], []
    for top in tops:
        url = top.get_absolute_url()
        children = []
        for child in top.children.all():
            if not child.is_active:
                continue
            image = thumb(child.image, 200) if child.image else photos.get(child.pk, "")
            entry = {"name": child.name, "url": f"{url}?sub={child.slug}", "image": image,
                     "icon": icon_for(child.name), "count": counts.get(child.pk, 0), "group": child.group}
            children.append(entry)
        own = counts.get(top.pk, 0) + sum(c["count"] for c in children)
        image = thumb(top.image, 200) if top.image else (
            photos.get(top.pk) or next((c["image"] for c in children if c["image"]), ""))
        groups = {}  # the "menu heading" of each subcategory, in menu order
        for child in children:
            groups.setdefault(child["group"], []).append(child)
        tree.append({"pk": top.pk, "slug": top.slug, "name": top.name, "label": top.label,
                     "url": url, "icon": icon_for(top.name),
                     "image": image, "count": own, "children": children,
                     "groups": [{"heading": h, "items": items} for h, items in groups.items()]})
        if top.is_trending:
            picked.append(tree[-1])
    circles = [{**t, "name": CIRCLE_NAMES.get(t["slug"], t["label"])} for t in (picked or tree) if t["image"]]
    return {"tree": tree, "for_you": circles[:FOR_YOU]}


def category_menu():
    data = cache.get(CACHE_KEY)
    if data is None:
        data = build()
        cache.set(CACHE_KEY, data, 600)
    return data


def clear(**kwargs):
    cache.delete(CACHE_KEY)


def connect():
    from apps.catalog.models import Category, Product, ProductImage
    for model in (Category, Product, ProductImage):
        post_save.connect(clear, sender=model, dispatch_uid=f"market-menu-save-{model.__name__}")
        post_delete.connect(clear, sender=model, dispatch_uid=f"market-menu-delete-{model.__name__}")

