"""Twenty demo sneaker listings for trying the store out (local trial database only).

    python manage.py demo_sneakers            # adds the listings that are missing
    python manage.py demo_sneakers --photos   # gives listings already in the database their demo stock photos
    python manage.py demo_sneakers --remove   # takes them out again (only listings nobody has ordered)

Everything here is clearly marked as a sample, so it is never mistaken for real stock:
- SKU DEMO-SNK-01 to DEMO-SNK-20, and a description that starts "Demo listing";
- labelled demo photos: free-licence stock photos of logo-free shoes (demo_sneaker_photos/, see CREDITS.md there),
  with the listing named and coloured to match the shoe in the photo; listings without one get a picture drawn here.
  Every photo is stamped "DEMO PHOTO";
- sample prices, and trial stock booked as an opening balance with the note "Trial stock (demo listing)".
Sizes are EU 37 to 44 (catalog.models.EU_SIZES), in one or two colours, through the normal variant and stock system.
Replace a listing's photos, price, stock and details with the real ones before selling it.
"""
import io
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from PIL import Image, ImageDraw, ImageFilter, ImageFont

PREFIX = "DEMO-SNK-"
NOTE = "Trial stock (demo listing)"
DESCRIPTION = ("Demo listing for trying the store: demo photos, a sample price and trial stock. Replace them with the "
               "real photos, price and stock before selling.")

# The shop's existing colour swatches; used only when a database does not have the colour yet.
HEX = {"Black": "#15130f", "Blush": "#cf9d97", "Burgundy": "#6a1f33", "Camel": "#b98246", "Coral": "#f0705a",
       "Denim": "#7d9ab5", "Fuchsia": "#b0237c", "Green": "#1f9a63", "Grey": "#8f9296", "Ivory": "#f3ecdf", "Mint": "#b9d9c5",
       "Navy": "#1f2a4d", "Rust": "#b5573a", "Sage": "#9fab9b", "Sand": "#cdb08a", "Scarlet": "#c01620", "Silver": "#b9b9bd",
       "Sky Blue": "#a9c6e4", "Tan": "#a9592c", "Tangerine": "#ef7d1a", "Teal": "#12626d", "White": "#ffffff"}

# (name, style subcategory, sample price in Taka, colours, upper material, height, closure, New Arrival)
LISTINGS = [
    ("Gum Sole Court Low", "sneakers-retro-court-gum-sole", 3650, ["White", "Navy"], "leather", "low", "lace", True),
    ("Navy Canvas Low", "sneakers-canvas", 3450, ["Navy"], "canvas", "low", "lace", False),
    ("Red Leather Court Low", "sneakers-classic-court-leather", 3950, ["Scarlet"], "leather", "low", "lace", True),
    ("Heritage Court Mid", "sneakers-classic-court-leather", 4350, ["Ivory", "Tan"], "leather", "mid", "lace", False),
    ("Sage Suede High Top", "sneakers-suede", 3750, ["Sage"], "suede", "high", "lace", True),
    ("Perforated Slip-On", "sneakers-slip-on", 3850, ["Sand"], "textile", "low", "slip_on", False),
    ("Contrast Stitch Canvas Low", "sneakers-canvas", 2450, ["Ivory"], "canvas", "low", "lace", True),
    ("Sparkle Canvas Low", "sneakers-canvas", 2750, ["White"], "canvas", "low", "lace", False),
    ("Black Leather Platform", "sneakers-platform", 4150, ["Black"], "leather", "low", "lace", True),
    ("Cream Leather Platform", "sneakers-platform", 3950, ["Ivory"], "leather", "low", "lace", False),
    ("White Leather Trainer", "sneakers-walking-training", 4650, ["White"], "leather", "low", "lace", True),
    ("Chunky Dad Trainer", "sneakers-chunky-layered", 4450, ["White", "Silver"], "pu", "low", "lace", False),
    ("Skate Pro Low", "sneakers-skate", 3250, ["Black", "Denim"], "suede", "low", "lace", False),
    ("Vulc Skate Mid", "sneakers-skate", 3350, ["Teal", "Black"], "canvas", "mid", "lace", True),
    ("Light-Up High Top", "sneakers-basketball", 4850, ["Black", "Scarlet"], "pu", "high", "lace", False),
    ("Court Hustle Mid", "sneakers-basketball", 4550, ["Black", "Tangerine"], "pu", "mid", "lace", False),
    ("Coral Fade Mesh Runner", "sneakers-running-mesh", 3550, ["Coral"], "mesh", "low", "lace", True),
    ("Sock-Fit Knit Trainer", "sneakers-walking-training", 3650, ["Grey"], "knit", "low", "lace", False),
    ("Light-Up Low", "sneakers-everyday", 2350, ["White"], "pu", "low", "lace", False),
    ("Fuchsia Knit Runner", "sneakers-running-mesh", 2950, ["Fuchsia"], "knit", "low", "lace", True),
]

PHOTO_DIR = Path(__file__).resolve().parents[2] / "demo_sneaker_photos"
# Listing number -> [(colour, file in PHOTO_DIR, view, what the photo shows)]; the first photo of a colour is its cover.
PHOTOS = {
    2: [("Navy", "demo-snk-02-navy-1.webp", "main", "the pair")],
    3: [("Scarlet", "demo-snk-03-scarlet-1.webp", "main", "the pair")],
    5: [("Sage", "demo-snk-05-sage-1.webp", "main", "the pair")],
    6: [("Sand", "demo-snk-06-sand-1.webp", "main", "the pair")],
    7: [("Ivory", "demo-snk-07-ivory-1.webp", "main", "the pair")],
    8: [("White", "demo-snk-08-white-1.webp", "main", "the pair")],
    9: [("Black", "demo-snk-09-black-1.webp", "main", "the pair")],
    10: [("Ivory", "demo-snk-10-ivory-1.webp", "main", "side view")],
    11: [("White", "demo-snk-11-white-1.webp", "main", "side view")],
    15: [("Black", "demo-snk-15-black-1.webp", "main", "side view"),
         ("Black", "demo-snk-15-black-2.webp", "", "the pair"),
         ("Scarlet", "demo-snk-15-scarlet-1.webp", "", "side view"),
         ("Scarlet", "demo-snk-15-scarlet-2.webp", "", "three-quarter view"),
         ("Scarlet", "demo-snk-15-scarlet-3.webp", "", "the pair"),
         ("Scarlet", "demo-snk-15-scarlet-4.webp", "closeup", "the light-up sole")],
    17: [("Coral", "demo-snk-17-coral-1.webp", "main", "side view")],
    18: [("Grey", "demo-snk-18-grey-1.webp", "main", "side view"),
         ("Grey", "demo-snk-18-grey-2.webp", "side", "inner side"),
         ("Grey", "demo-snk-18-grey-3.webp", "back", "front and back")],
    19: [("White", "demo-snk-19-white-1.webp", "main", "side view"),
         ("White", "demo-snk-19-white-2.webp", "", "the pair")],
    20: [("Fuchsia", "demo-snk-20-fuchsia-1.webp", "main", "the pair")],
}
STOCK_ALT = "Demo stock photo"
CATEGORY_PHOTO = "demo-snk-03-scarlet-1.webp"


def trial_stock(listing, colour, size):
    """A fixed, varied pattern: mostly 1 to 6 pairs, some sizes sold out (to try the disabled sizes)."""
    value = (listing * 7 + colour * 5 + size * 3) % 8
    return 0 if value in (0, 5) else value


def font(size):
    for name in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def shade(rgb, by):
    return tuple(max(0, min(255, round(c + by))) for c in rgb)


def demo_photo(name, colour_name, hex_code, cut, gum=False):
    """A three-quarter style drawing of the sneaker in this colour on a light studio background, stamped DEMO PHOTO."""
    W, H = 1600, 1200
    colour = tuple(int(hex_code.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    light = sum(colour) > 600
    img = Image.new("RGB", (W, H), (240, 240, 234))
    shadow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shadow).ellipse((330, 880, 1330, 960), fill=120)
    img.paste((205, 207, 198), (0, 0), shadow.filter(ImageFilter.GaussianBlur(28)))
    d = ImageDraw.Draw(img)
    top = {"low": 470, "mid": 360, "high": 250}[cut]
    sole = (196, 140, 82) if gum else (250, 250, 246)
    edge = (150, 150, 146) if light else shade(colour, -45)
    # sole and toe bumper
    d.rounded_rectangle((300, 790, 1320, 900), radius=55, fill=sole, outline=(170, 170, 165), width=4)
    d.line((340, 845, 1290, 845), fill=shade(sole, -25), width=5)
    # upper: heel collar on the left, toe on the right
    upper = [(330, 800), (330, top + 40), (380, top), (520, top + 10), (640, 520), (900, 560), (1180, 640),
             (1290, 700), (1310, 800)]
    d.polygon(upper, fill=colour, outline=edge, width=6)
    # toe cap and heel tab in a slightly different tone
    d.polygon([(1060, 610), (1180, 640), (1290, 700), (1310, 800), (1040, 800)], fill=shade(colour, -22 if light else 26),
              outline=edge, width=4)
    d.polygon([(330, 800), (330, top + 40), (380, top), (430, top + 4), (430, 800)], fill=shade(colour, -30 if light else 30),
              outline=edge, width=4)
    # side panel (plain, no brand marks) and eyestay with laces
    d.line((470, 735, 980, 650), fill=shade(colour, -40 if light else 45), width=26)
    d.polygon([(560, top + 30), (640, 520), (900, 560), (880, 610), (620, 580), (540, top + 90)],
              fill=shade(colour, -15 if light else 18), outline=edge, width=3)
    for n in range(5):
        x = 600 + n * 60
        y = 520 + n * 9
        d.line((x, y, x + 50, y + 34), fill=(250, 250, 246), width=12)
        d.ellipse((x - 9, y - 9, x + 9, y + 9), fill=shade(colour, -60 if light else -30))
    # labels
    d.rounded_rectangle((60, 56, 418, 130), radius=37, fill=(22, 26, 23))
    d.text((96, 70), "DEMO PHOTO", fill=(200, 239, 114), font=font(40))
    d.text((64, 1060), f"{name} · {colour_name}", fill=(22, 26, 23), font=font(40))
    d.text((64, 1112), "Sample image for testing. Replace it with the real product photo.", fill=(95, 103, 96),
           font=font(30))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def add_photos(product, number, name, colours, cut, gum):
    """Creates the listing's photos through the normal product image system; returns {colour name: cover photo}."""
    from apps.catalog.models import Color, ProductImage
    covers = {}
    if number in PHOTOS:
        for order, (colour_name, filename, view, shows) in enumerate(PHOTOS[number]):
            photo = ProductImage(product=product, order=order, view=view,
                                 alt_text=f"{STOCK_ALT}: {name} in {colour_name}, {shows}")
            photo.image.save(filename, ContentFile((PHOTO_DIR / filename).read_bytes()), save=True)
            covers.setdefault(colour_name, photo)
        return covers
    for c, colour_name in enumerate(colours):
        colour = Color.objects.get(name=colour_name)
        photo = ProductImage(product=product, order=c, view=ProductImage.View.MAIN if c == 0 else "",
                             alt_text=f"Demo photo: {name} in {colour_name}")
        photo.image.save(f"{product.sku.lower()}-{c + 1}.png",
                         ContentFile(demo_photo(name, colour_name, colour.hex_code, cut, gum=gum)), save=True)
        covers[colour_name] = photo
    return covers


class Command(BaseCommand):
    help = "Adds 20 clearly marked demo sneaker listings to the local trial database (or --photos, --remove)."

    def add_arguments(self, parser):
        parser.add_argument("--photos", action="store_true",
                            help="Give demo listings already in the database their demo stock photos, name and colour.")
        parser.add_argument("--remove", action="store_true", help="Remove the demo listings nobody has ordered.")

    def handle(self, *args, **options):
        from apps.catalog.models import Product
        if options["remove"]:
            self.remove(Product)
            return
        if options["photos"]:
            self.refit_all(Product)
            return
        made = 0
        for number, listing in enumerate(LISTINGS, 1):
            sku = f"{PREFIX}{number:02d}"
            if Product.objects.filter(sku=sku).exists():
                continue
            self.add(number, sku, *listing)
            made += 1
        total = Product.objects.filter(sku__startswith=PREFIX).count()
        self.stdout.write(self.style.SUCCESS(f"{made} demo sneaker listing(s) added; {total} in the shop."))

    @transaction.atomic
    def add(self, number, sku, name, style, price, colours, material, cut, closure, new):
        from apps.catalog.models import EU_SIZES, Category, Color, Product, ProductVariant, Size
        from apps.catalog.sneakers import add_sneakers
        from apps.stock import services as stock
        add_sneakers(Category)
        product = Product.objects.create(
            name=name, sku=sku, category=Category.objects.get(slug=style), price=price, unit="pair",
            upper_material=material, cut=cut, closure=closure, is_new_arrival=new, status=Product.Status.ACTIVE,
            description=DESCRIPTION, details="Demo listing: sample price and trial stock.")
        sizes = {s.name: s for s in Size.objects.filter(name__in=EU_SIZES)}
        for colour_name in colours:
            Color.objects.get_or_create(name=colour_name, defaults={"hex_code": HEX[colour_name]})
        covers = add_photos(product, number, name, colours, cut, "gum" in style)
        for c, colour_name in enumerate(colours):
            colour = Color.objects.get(name=colour_name)
            for size_name in EU_SIZES:
                variant = ProductVariant.objects.create(product=product, size=sizes[size_name], color=colour,
                                                        image=covers[colour_name])
                pairs = trial_stock(number, c, int(size_name))
                if pairs:
                    stock.adjust(variant, pairs, stock.R.OPENING, note=NOTE)
        return product

    def refit_all(self, Product):
        done, skipped = 0, []
        for number in PHOTOS:
            sku = f"{PREFIX}{number:02d}"
            product = Product.objects.filter(sku=sku).first()
            if product is None:
                continue
            reason = self.refit(product, number)
            if reason:
                skipped.append(f"{sku} ({reason})")
            else:
                done += 1
        self.stdout.write(self.style.SUCCESS(f"{done} demo listing(s) given their demo stock photos."))
        # The Sneakers tile under Shop by Category: a demo stock photo, only while the category has no photo of its own.
        from apps.catalog.models import Category
        sneakers = Category.objects.filter(slug="sneakers").first()
        if sneakers and not sneakers.image:
            sneakers.image.save(CATEGORY_PHOTO, ContentFile((PHOTO_DIR / CATEGORY_PHOTO).read_bytes()), save=True)
            self.stdout.write(f"The Sneakers category tile now uses {CATEGORY_PHOTO}.")
        for line in skipped:
            self.stdout.write(f"Left as it was: {line}")

    def refit(self, product, number):
        """Renames and recolours a demo listing to match its photos, and swaps the drawn pictures for them.
        A listing that already has them, or that a customer has ordered or has in their bag, is left as it is.
        Returns why it was left, or "" when it was changed."""
        from django.db.models import ProtectedError

        from apps.cart.models import CartItem
        from apps.catalog.models import Category, Color
        from apps.catalog.media_files import delete_unused
        from apps.orders.models import OrderItem
        from apps.catalog.sneakers import add_sneakers
        if product.images.filter(alt_text__startswith=STOCK_ALT).exists():
            return "already has its photos"
        if OrderItem.objects.filter(product=product).exists():
            return "has orders"
        if CartItem.objects.filter(variant__product=product).exists():
            return "is in a customer's bag"
        name, style, price, colours, material, cut, closure, new = LISTINGS[number - 1]
        add_sneakers(Category)
        old_names = [i.image.name for i in product.images.all()]
        try:
            with transaction.atomic():
                product.name, product.slug = name, ""  # a fresh slug from the new name
                product.category = Category.objects.get(slug=style)
                product.upper_material, product.cut, product.closure = material, cut, closure
                product.save()
                variants = list(product.variants.select_related("color").order_by("id"))
                old_colours = list(dict.fromkeys(v.color for v in variants))
                for extra in old_colours[len(colours):]:  # trial variants of a colour the photos do not show
                    product.variants.filter(color=extra).delete()
                product.images.all().delete()
                covers = add_photos(product, number, name, colours, cut, "gum" in style)
                for c, colour_name in enumerate(colours):
                    colour, _ = Color.objects.get_or_create(name=colour_name, defaults={"hex_code": HEX[colour_name]})
                    if c < len(old_colours):
                        for variant in product.variants.filter(color=old_colours[c]):
                            variant.color, variant.image = colour, covers[colour_name]
                            variant.save()
                transaction.on_commit(lambda: delete_unused(old_names))
        except ProtectedError:
            return "stock records refer to its sizes"
        return ""

    def remove(self, Product):
        from apps.catalog.media_files import delete_unused
        from apps.orders.models import OrderItem
        ordered = set(OrderItem.objects.filter(product__sku__startswith=PREFIX).values_list("product_id", flat=True))
        removed = 0
        for product in Product.objects.filter(sku__startswith=PREFIX).exclude(pk__in=ordered):
            names = [i.image.name for i in product.images.all()]
            with transaction.atomic():
                product.delete()
                transaction.on_commit(lambda names=names: delete_unused(names))
            removed += 1
        self.stdout.write(f"{removed} demo listing(s) removed; {len(ordered)} kept because they have orders.")
