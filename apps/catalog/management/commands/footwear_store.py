"""Turn the catalogue into a footwear store: Men, Women, Kids and Unisex (December 2026).

    manage.py footwear_store            shows what would change, changes nothing
    manage.py footwear_store --apply    makes the changes in one transaction

Nothing is deleted. Footwear products move to their new category and keep their web address, photos, options,
prices and stock. Every other product is archived and every other department is switched off, so they leave the
shop but stay in the dashboard, and old orders, payments and messages still point at them. Running it again
changes nothing, and categories edited by the owner afterwards are left as they are.
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

OLD_FOOTWEAR = "footwear"

# department: (name, order, [(menu heading, [(name, style family)])]). Web address: <department>-<name>.
TAXONOMY = {
    "men": ("Men", [
        ("Formal", [("Oxford Shoes", "formal"), ("Derby Shoes", "formal"), ("Brogues", "formal"),
                    ("Loafers", "formal"), ("Monk Straps", "formal")]),
        ("Casual", [("Casual Shoes", "casual"), ("Driving Shoes", "casual")]),
        ("Sneakers & Sports", [("Sneakers", "sneakers"), ("Running & Sports Shoes", "sneakers"),
                               ("Hiking Shoes", "outdoor")]),
        ("Boots", [("Chelsea Boots", "boots"), ("Ankle Boots", "boots")]),
        ("Sandals & Slippers", [("Open-Toe Sandals", "sandals"), ("Leather Sandals", "sandals"),
                                ("Sports Sandals", "sandals"), ("Flip-Flops", "sandals"), ("Slides", "sandals"),
                                ("Slippers", "sandals")]),
    ]),
    "women": ("Women", [
        ("Flats", [("Flats", "flats"), ("Ballet Flats", "flats"), ("Loafers", "flats"), ("Mules", "flats"),
                   ("Clogs", "flats")]),
        ("Heels", [("Pumps", "heels"), ("Stilettos", "heels"), ("Block Heels", "heels"), ("Kitten Heels", "heels"),
                   ("Wedges", "heels"), ("Bridal Shoes", "bridal")]),
        ("Sneakers & Sports", [("Sneakers", "sneakers"), ("Sports Shoes", "sneakers")]),
        ("Boots", [("Ankle Boots", "boots"), ("Knee-High Boots", "boots")]),
        ("Sandals & Slides", [("Flat Sandals", "sandals"), ("Heeled Sandals", "sandals"),
                              ("Platform Sandals", "sandals"), ("Slides", "sandals"), ("Flip-Flops", "sandals")]),
    ]),
    "kids": ("Kids", [
        ("Shoes", [("Boys' Shoes", "casual"), ("Girls' Shoes", "casual"), ("School Shoes", "school"),
                   ("Sneakers", "sneakers")]),
        ("Sandals & Slippers", [("Sandals", "sandals"), ("Slippers", "sandals")]),
    ]),
    "unisex": ("Unisex", [
        ("Everyday", [("Walking Shoes", "sneakers"), ("Training Shoes", "sneakers")]),
        ("Outdoor", [("Outdoor Footwear", "outdoor"), ("Waterproof Footwear", "outdoor")]),
    ]),
}

# (slug, name, description, rule categories). Products can also be ticked one by one in the dashboard.
COLLECTIONS = [
    ("mens-open-toe-sandals", "Men's Open-Toe Sandals", "Open-toe sandals for men.", ["men-open-toe-sandals"]),
    ("walking", "Walking Shoes", "", ["unisex-walking-shoes"]),
    ("training", "Training", "", ["unisex-training-shoes"]),
    ("outdoor", "Outdoor", "", ["unisex-outdoor-footwear", "men-hiking-shoes"]),
    ("waterproof", "Waterproof", "", ["unisex-waterproof-footwear"]),
    ("premium-leather", "Premium Leather", "", []),
    ("summer", "Summer Collection", "", []),
    ("winter", "Winter Collection", "", []),
]

# SKU: new category. Chosen from the photos and descriptions of the shoes already in the shop.
MOVES = {
    "DEMO-063": "women-ankle-boots", "DEMO-059": "women-ankle-boots", "DEMO-053": "women-platform-sandals",
    "DEMO-024": "women-pumps", "DEMO-010": "women-pumps", "DEMO-023": "women-stilettos", "DEMO-016": "women-flats",
    "DEMO-047": "men-running-sports-shoes", "DEMO-045": "men-sneakers", "DEMO-021": "men-monk-straps",
    "DEMO-013": "men-derby-shoes",
}
# Only facts the product's own name or description already states.
FACTS = {
    "DEMO-016": {"upper_material": "suede", "closure": "slip_on"}, "DEMO-047": {"upper_material": "mesh"},
    "DEMO-021": {"closure": "buckle"}, "DEMO-059": {"closure": "slip_on"},
}
# The foot lengths the size guide page has always shown. UK sizes are left empty: none were supplied.
GENERAL_CHART = [["36", "", "23.0"], ["37", "", "23.7"], ["38", "", "24.3"], ["39", "", "25.0"], ["40", "", "25.7"],
                 ["41", "", "26.3"], ["42", "", "27.0"], ["43", "", "27.7"], ["44", "", "28.3"]]
EU_SIZES = range(17, 48)

# Store texts about gadgets: replaced only where they still read exactly like this.
TEXTS = [
    ("slogan", "Gadgets, electronics and consumer products, sold directly by {brand}",
     "Shoes and sandals, sold directly by {brand}"),
    ("footer_text", "Gadgets, electronics and consumer products, sold directly by {brand}",
     "Shoes and sandals, sold directly by {brand}"),
    ("description", "Smart gadgets, electronics, shoes, bags, watches and innovative consumer products, at retail and "
                    "wholesale prices, delivered across Bangladesh.",
     "Shoes, sandals, sneakers and boots, delivered across Bangladesh."),
]


def slug_for(department, name):
    from django.utils.text import slugify
    return f"{department}-{slugify(name.replace('&', ' ').replace(chr(39), ''))}"


class Command(BaseCommand):
    help = "Turn the catalogue into a footwear store (dry run unless --apply)"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Make the changes")

    @transaction.atomic
    def handle(self, *args, apply=False, **options):
        from apps.catalog.models import Category, Collection, Product, ProductVariant, Size, SizeChart
        from apps.core.models import Banner, SiteSettings
        from apps.marketplace import menu

        self.changes = 0
        first_run = not Category.objects.filter(needs_size=True).exists()

        # 1. Departments and subcategories.
        for order, (slug, (name, groups)) in enumerate(TAXONOMY.items(), 1):
            top, created = Category.objects.get_or_create(slug=slug, defaults={
                "name": name, "order": order, "needs_size": True})
            if created:
                self.note(f"new department: {name}")
            elif first_run:  # a department of that name from the earlier shop
                top.parent, top.needs_size, top.is_active, top.order = None, True, True, order
                top.save()
                self.note(f"department reused: {top.name}")
            n = 0
            for heading, subs in groups:
                for sub, style in subs:
                    n += 1
                    _obj, created = Category.objects.get_or_create(slug=slug_for(slug, sub), defaults={
                        "name": sub, "parent": top, "group": heading, "style": style, "order": n})
                    if created:
                        self.note(f"new subcategory: {name} / {sub}")

        # Sneakers, the first department (2026-12), with its twelve styles.
        from apps.catalog.sneakers import add_sneakers
        add_sneakers(Category, self.note)

        # 2. Shoes already in the shop move to their new place.
        old = Q(category__slug=OLD_FOOTWEAR) | Q(category__parent__slug=OLD_FOOTWEAR)
        unplaced = []
        for product in Product.objects.filter(old):
            target = MOVES.get(product.sku)
            if not target:
                unplaced.append(product)
                continue
            product.category = Category.objects.get(slug=target)
            for field, value in FACTS.get(product.sku, {}).items():
                if not getattr(product, field):
                    setattr(product, field, value)
            product.save()
            self.note(f"moved: {product.name} -> {product.category}")

        # 3. Everything else leaves the shop, but is kept.
        shoes = Product.objects.footwear().values("pk")
        others = Product.objects.exclude(pk__in=shoes).filter(status=Product.Status.ACTIVE) if first_run else (
            Product.objects.none())
        for product in others:
            product.status = Product.Status.ARCHIVED
            product.save()
            self.note(f"archived (kept in the dashboard): {product.name}")
        if first_run:
            for top in Category.objects.filter(parent=None, is_active=True, needs_size=False):
                top.is_active = False
                top.save()
                self.note(f"department switched off: {top.name}")
            for product in Product.objects.filter(pk__in=shoes, unit="piece"):
                product.unit = "pair"
                product.save()
                self.note(f"sold by the pair: {product.name}")

        # 4. EU sizes, in number order.
        for number in EU_SIZES:
            size, created = Size.objects.get_or_create(name=str(number), defaults={"order": 100 + number})
            if created:
                self.note(f"new size: EU {number}")
            elif size.order != 100 + number:
                size.order = 100 + number
                size.save()
                self.note(f"size order: EU {number}")
        if not SizeChart.objects.exists():
            SizeChart.objects.create(
                name="General foot length guide", rows=GENERAL_CHART, is_general=True,
                source="The footwear table of the store's earlier size guide page. Not from a supplier.",
                note="A general guide. Fit varies by brand and style, so check the size guide of the shoe you are buying.")
            self.note("general size guide created from the earlier size guide page (UK sizes empty)")

        # 5. Collections, hidden from the shop until they have products.
        for order, (slug, name, description, rules) in enumerate(COLLECTIONS):
            col, created = Collection.objects.get_or_create(slug=slug, defaults={
                "name": name, "description": description, "order": order})
            if created:
                col.categories.set(Category.objects.filter(slug__in=rules))
                self.note(f"new collection: {name}")

        # 6. Banners that lead to departments no longer in the shop are switched off, never deleted.
        for banner in Banner.objects.filter(is_active=True, link__startswith="/shop/"):
            slug = banner.link.removeprefix("/shop/").split("/")[0]
            if Category.objects.filter(slug=slug, is_active=False).exists() and slug != OLD_FOOTWEAR:
                banner.is_active = False
                banner.save()
                self.note(f"banner switched off: {banner.title} ({banner.link})")

        # 7. Store texts.
        store = SiteSettings.objects.first()
        if store:
            for field, before, after in TEXTS:
                if getattr(store, field) == before.format(brand=store.brand_name):
                    setattr(store, field, after.format(brand=store.brand_name))
                    store.save()
                    self.note(f"store {field.replace('_', ' ')} now describes footwear")

        for product in unplaced:
            self.stdout.write(self.style.WARNING(
                f"not moved, choose its category in the dashboard: {product.name} ({product.sku})"))
        unsized = ProductVariant.objects.filter(product__in=Product.objects.footwear(), size=None)
        for variant in unsized.select_related("product"):
            self.stdout.write(self.style.WARNING(f"no size, so it cannot be sold: {variant.product.name}"))
        if not apply:
            transaction.set_rollback(True)
        transaction.on_commit(menu.clear)
        self.stdout.write(self.style.SUCCESS(
            f"{self.changes} change(s) {'made' if apply else 'would be made. Nothing was changed; add --apply'}."))

    def note(self, text):
        self.changes += 1
        self.stdout.write(text)
