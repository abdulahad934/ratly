"""Turn the old fashion catalogue into the multi-category marketplace (December 2026).

    manage.py reshape_catalogue            shows what would change, changes nothing
    manage.py reshape_catalogue --apply    makes the changes in one transaction

Deleted: clothing (Women's Fashion, Men's Fashion, Kids and all their subcategories), jewellery (Necklaces,
Rings & Earrings), the fashion banners, collections and style-gallery photos, and the empty Phase 1 departments
that are not on the new list. Kept: Shoes & Footwear, Bags & Travel Accessories (with Wallets & Belts and
Sunglasses), Watches & Wearables and Smart Gadgets & Electronics, with all their products.

Orders, payments and customer accounts are never deleted: an order line keeps its own copy of the product name,
SKU and price, and only its link to the deleted product is cleared. Photo files are removed only when no row
anywhere still refers to them (conversations keep a copy of the product photo, so those files stay).
Running it again after it has been applied changes nothing.
"""
from django.apps import apps
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction
from django.db.models import Q

CLOTHING_TREES = ["women", "men", "kids"]  # the department and every subcategory under it
JEWELLERY = ["necklaces", "rings-earrings"]
EMPTY_DEPARTMENTS = [  # added in Phase 1, never used, not on the new list
    "home-garden", "beauty-personal-care", "sports-entertainment", "packaging-printing", "toys-baby-products",
    "machinery-industrial-products", "shoes-accessories", "luggage-bags-cases",
]
OLD_MENU_HEADINGS = ["Women", "Men", "Carry", "Finishing touches"]  # fashion headings over shoe and bag subcategories
FASHION_COLLECTIONS = ["winter-edit", "festive-wardrobe", "desk-to-dinner"]
FASHION_GALLERY = ["Organza sleeves in a golden field", "Umber biker jacket", "Single-breasted overcoat",
                   "Lace and knit on the rail", "Embroidered kameez"]

# (current slug, name, new slug or None to keep the address, menu label, order, description)
KEEP = [
    ("consumer-electronics", "Smart Gadgets & Electronics", "smart-gadgets-electronics", "Gadgets", 0,
     "Everyday smart devices and electronics."),
    ("footwear", "Shoes & Footwear", None, "Shoes", 1, "Heels, boots, sandals, formal shoes and trainers."),
    ("accessories", "Bags & Travel Accessories", None, "Bags & Travel", 2,
     "Bags, wallets, belts, sunglasses and travel essentials."),
    ("jewelry-watches", "Watches & Wearables", "watches-wearables", "Watches", 3,
     "Watches, smart watches and fitness bands."),
    ("mobile-phones-accessories", "Mobile Phones & Accessories", None, "Phones", 4,
     "Phones, cases, cables, holders and screen protectors."),
    ("computers-laptops", "Computer Accessories", "computer-accessories", "Computer", 6,
     "Keyboards, mice, hubs, stands and storage."),
    ("automotive-accessories", "Car & Automotive Gadgets", "car-automotive-gadgets", "Car", 15,
     "Car chargers, phone mounts, dash cameras and in-car gadgets."),
]
MOVE = [("watches", "watches-wearables")]  # subcategory, new department
NEW = [
    ("Wireless Earbuds & Headphones", "Audio", 5, "Wireless earbuds, headphones and headsets."),
    ("Gaming Accessories", "Gaming", 7, "Controllers, gaming mice, keyboards and headsets."),
    ("Cameras & Photography", "Cameras", 8, "Cameras, action cameras, lenses, tripods and lighting."),
    ("Drones & RC Gadgets", "Drones & RC", 9, "Camera drones, remote-control cars and accessories."),
    ("Smart Home Devices", "Smart Home", 10, "Smart plugs, sensors, doorbells and home automation."),
    ("Bluetooth Speakers", "Speakers", 11, "Portable and home Bluetooth speakers."),
    ("Power Banks & Chargers", "Power", 12, "Power banks, wall chargers, cables and wireless chargers."),
    ("LED & Lighting", "Lighting", 13, "LED strips, lamps, bulbs and rechargeable lights."),
    ("Kitchen Gadgets", "Kitchen", 14, "Small kitchen appliances and handy kitchen tools."),
    ("Travel Gadgets", "Travel", 16, "Adapters, organisers, neck pillows and travel tech."),
    ("Security Cameras", "Security", 17, "Wi-Fi cameras, doorbell cameras and recorders."),
    ("Projectors", "Projectors", 18, "Home, portable and mini projectors."),
    ("Innovative Consumer Products", "Innovative", 19, "New and useful everyday products."),
]
OLD_TEXT = {  # changed only while they still read exactly like this, so the owner's own wording is never replaced
    "brand_name": ("FASHION STORE", "AVENZO"),
    "slogan": ("Everyday style for all of Bangladesh", "Gadgets, electronics and consumer products, sold directly by AVENZO"),
    "footer_text": ("Everyday style for all of Bangladesh", "Gadgets, electronics and consumer products, sold directly by AVENZO"),
    "description": ("Fashion for women, men and kids, with footwear and accessories, delivered across Bangladesh.",
                    "Smart gadgets, electronics, shoes, bags, watches and innovative consumer products, "
                    "at retail and wholesale prices, delivered across Bangladesh."),
}


def file_fields():
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            if isinstance(field, models.FileField):
                yield model, field


class Command(BaseCommand):
    help = "Remove the clothing catalogue and set up the marketplace categories (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Make the changes. Without it nothing changes.")

    def handle(self, *args, apply=False, **options):
        from apps.catalog.models import Category, Collection, Product, ProductImage, ProductVariant
        from apps.core.models import Banner, GalleryImage
        from apps.orders.models import OrderItem

        self.say = self.stdout.write
        if Category.objects.filter(needs_size=True).exists():
            raise CommandError("This is a footwear store now: Men, Women and Kids hold shoes, not clothing, and this "
                               "command would delete them. Nothing was changed.")
        missing = [slug for slug, _name, new_slug, *_rest in KEEP
                   if not Category.objects.filter(slug__in=[slug, new_slug or slug]).exists()]
        if missing:
            raise CommandError(f"Categories to keep were not found: {', '.join(missing)}. Nothing was changed.")

        cats = Category.objects.filter(Q(slug__in=CLOTHING_TREES) | Q(parent__slug__in=CLOTHING_TREES)
                                       | Q(slug__in=JEWELLERY))
        empty = Category.objects.filter(slug__in=EMPTY_DEPARTMENTS)
        if Product.objects.filter(Q(category__in=empty) | Q(category__parent__in=empty)).exists():
            raise CommandError("A department due to be removed now has products. Nothing was changed.")
        products = Product.objects.filter(category__in=cats)
        variants = ProductVariant.objects.filter(product__in=products)
        banners = Banner.objects.filter(Q(link__regex=r"^/shop/(women|men|kids)/")
                                        | Q(link__in=[f"/collections/{s}/" for s in FASHION_COLLECTIONS]))
        collections = Collection.objects.filter(slug__in=FASHION_COLLECTIONS)
        gallery = GalleryImage.objects.filter(alt_text__in=FASHION_GALLERY)

        self.say(self.style.MIGRATE_HEADING("Products to delete"))
        for p in products.select_related("category__parent").order_by("category__parent__name", "category__name"):
            self.say(f"  {p.pk:>4}  {p.category}  |  {p.name}")
        self.say(self.style.MIGRATE_HEADING("Categories to delete"))
        for c in (cats | empty).select_related("parent").order_by("parent_id", "name"):
            self.say(f"  {c.pk:>4}  {c}")
        self.say(self.style.MIGRATE_HEADING("Content to delete"))
        for o in [*banners, *collections, *gallery]:
            self.say(f"  {type(o).__name__}: {o}")
        kept = Product.objects.exclude(pk__in=products)
        self.say(self.style.MIGRATE_HEADING(f"Products kept: {kept.count()}"))
        for p in kept.select_related("category__parent").order_by("category__parent__name", "category__name"):
            self.say(f"  {p.pk:>4}  {p.category}  |  {p.name}")

        counts = {
            "products": products.count(), "variants": variants.count(),
            "product photos": ProductImage.objects.filter(product__in=products).count(),
            "categories": (cats | empty).count(), "banners": banners.count(), "collections": collections.count(),
            "gallery photos": gallery.count(),
            "order lines unlinked (kept)": OrderItem.objects.filter(product__in=products).count(),
        }
        for model, field in [("cart.WishlistItem", "product"), ("stock.StockMovement", "variant__product"),
                             ("catalog.Inventory", "variant__product"), ("cart.CartItem", "variant__product"),
                             ("catalog.Review", "product")]:
            counts[model] = apps.get_model(model).objects.filter(**{f"{field}__in": products}).count()
        self.say(self.style.MIGRATE_HEADING("Counts"))
        for key, value in counts.items():
            self.say(f"  {key}: {value}")
        if not apply:
            self.say(self.style.WARNING("Dry run: nothing changed. Run again with --apply to make these changes."))
            return

        # Every file the deleted rows point to; removed afterwards only if nothing else still uses it.
        doomed = set()
        for queryset, names in [(ProductImage.objects.filter(product__in=products), ["image"]),
                                (products, ["video"]), (banners, ["image"]), (collections, ["image"]),
                                (gallery, ["image"]), (cats | empty, ["image", "menu_image"])]:
            for row in queryset.values(*names):
                doomed.update(v for v in row.values() if v)
        cert = apps.get_model("catalog.ProductCertificate")
        doomed.update(n for n in cert.objects.filter(product__in=products).values_list("document", flat=True) if n)

        with transaction.atomic():
            for obj in [banners, collections, gallery]:
                obj.delete()
            products.delete()  # order lines keep their copy, stock history and wishlist entries go with them
            Category.objects.filter(Q(parent__slug__in=CLOTHING_TREES) | Q(slug__in=JEWELLERY)).delete()
            Category.objects.filter(Q(slug__in=CLOTHING_TREES) | Q(slug__in=EMPTY_DEPARTMENTS)).delete()
            for slug, name, new_slug, label, order, description in KEEP:
                cat = Category.objects.filter(slug__in=[slug, new_slug or slug]).first()
                cat.name, cat.menu_label, cat.order, cat.description = name, label, order, description
                cat.slug, cat.is_active, cat.parent = new_slug or cat.slug, True, None
                cat.save()
            for child, parent in MOVE:
                Category.objects.filter(slug=child).update(parent=Category.objects.get(slug=parent))
            Category.objects.filter(parent__isnull=False, group__in=OLD_MENU_HEADINGS).update(group="")
            for name, label, order, description in NEW:
                if not Category.objects.filter(name=name, parent=None).exists():
                    Category.objects.create(name=name, menu_label=label, order=order, description=description)
            settings = apps.get_model("core.SiteSettings").objects.first()
            if settings:
                for field, (old, new) in OLD_TEXT.items():
                    if getattr(settings, field, None) == old:
                        setattr(settings, field, new)
                settings.save()
        self.clear_caches()
        removed = self.remove_files(doomed)
        self.say(self.style.SUCCESS(f"Done. {removed} unused photo files removed (with their resized copies)."))

    def clear_caches(self):
        from django.core.cache import cache
        cache.clear()  # menu, site settings and homepage data are rebuilt on the next request

    def remove_files(self, doomed):
        used = set()
        for model, field in file_fields():
            used.update(model._default_manager.exclude(**{field.name: ""}).values_list(field.name, flat=True))
        try:
            widths = default_storage.listdir("cache")[0]
        except (FileNotFoundError, NotImplementedError):
            widths = []
        removed = 0
        for name in sorted(doomed - used):
            for path in [name, *(f"cache/{w}/{name}" for w in widths)]:
                if default_storage.exists(path):
                    default_storage.delete(path)
                    removed += path == name
        return removed
