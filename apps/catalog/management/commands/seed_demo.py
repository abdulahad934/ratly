"""Development-only sample catalogue. Photos: Unsplash licence (see demo_assets/CREDITS.md)."""
import io
import random
from decimal import Decimal

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image

from apps.catalog.models import (Category, Collection, Color, Inventory, Product, ProductImage, ProductVariant, Size)
from apps.core.models import Banner, GalleryImage
from apps.orders.models import Coupon

COLORS = {"Ivory": "#f3ecdf", "White": "#ffffff", "Black": "#15130f", "Camel": "#b98246", "Burgundy": "#6a1f33",
          "Blush": "#cf9d97", "Plum": "#5b1f52", "Scarlet": "#c01620", "Navy": "#1f2a4d", "Sky Blue": "#a9c6e4",
          "Emerald": "#2e6b5c", "Teal": "#12626d", "Tan": "#a9592c", "Brown": "#5d3a24", "Sand": "#cdb08a",
          "Rust": "#b5573a", "Gold": "#c9a66b", "Silver": "#b9b9bd", "Tangerine": "#ef7d1a", "Green": "#1f9a63", "Coral": "#f0705a", "Grey": "#8f9296",
          "Mint": "#b9d9c5", "Mustard": "#d79a1f", "Denim": "#7d9ab5"}
SIZES = ["0-1Y", "2-3Y", "4-5Y", "6-7Y", "8-9Y", "XS", "S", "M", "L", "XL", "XXL", "30", "32", "34", "36", "37", "38", "39", "40", "41", "42", "43", "44"]
CLOTHES, TROUSERS = ["S", "M", "L", "XL"], ["30", "32", "34", "36"]
KIDS, BABY = ["2-3Y", "4-5Y", "6-7Y", "8-9Y"], ["0-1Y", "2-3Y"]
WOMENS_SHOES, MENS_SHOES = ["36", "37", "38", "39", "40"], ["40", "41", "42", "43", "44"]

# slug: (name, menu label, photo, second menu photo, description, [(menu heading, name, trending photo)])
CATEGORIES = {
    "women": ("Women's Fashion", "Women", "camel-coat", "salwar-full", "Sarees, salwar kameez, dresses and winter layers.", [
        ("Ethnic wear", "Sarees", "silk-saree"), ("Ethnic wear", "Salwar Kameez", "salwar-kameez"),
        ("Western wear", "Dresses", "burgundy-dress"), ("Western wear", "Tops & Tunics", ""),
        ("Western wear", "Trousers & Skirts", ""), ("Winter wear", "Women's Coats", ""),
        ("Winter wear", "Knitwear", "blue-turtleneck")]),
    "men": ("Men's Fashion", "Men", "rust-overshirt", "black-suit", "Polos, shirts, tailoring and jackets.", [
        ("Formal", "Suits & Blazers", "check-blazer"), ("Formal", "Formal Shirts", ""),
        ("Casual", "Polos", "polo"), ("Casual", "T-Shirts", "white-tee"), ("Casual", "Trousers", ""),
        ("Winter wear", "Jackets & Coats", "denim-jacket"), ("Winter wear", "Hoodies", "")]),
    "kids": ("Kids", "", "kids-polka", "kids-track", "Easy, hard-wearing clothes for little people.", [
        ("Girls", "Girls' Dresses & Tops", "kids-dress"), ("Boys", "Boys' Tops", ""), ("Boys", "Boys' Sets", "kids-cardigan"),
        ("Baby & outerwear", "Baby Wear", ""), ("Baby & outerwear", "Kids' Outerwear", "")]),
    "footwear": ("Footwear", "", "nude-pump", "tan-boot", "Heels, boots, formal shoes and trainers.", [
        ("Women", "Heels", "teal-pump"), ("Women", "Boots", ""), ("Women", "Flats & Sandals", ""),
        ("Men", "Formal Shoes", "monk-strap"), ("Men", "Trainers", "")]),
    "accessories": ("Accessories", "", "teal-satchel", "minimal-watch", "Bags, jewellery, watches and leather goods.", [
        ("Carry", "Bags", "blush-chain-bag"), ("Carry", "Wallets & Belts", ""), ("Jewellery", "Necklaces", ""),
        ("Jewellery", "Rings & Earrings", ""), ("Finishing touches", "Watches", ""),
        ("Finishing touches", "Sunglasses", "round-sunglasses")]),
}
# Created hidden: switch it on in the dashboard once you add your own panjabis.
HIDDEN = ("men", "Ethnic wear", "Panjabi")

# photo, name, subcategory, price, discount price, colours, sizes, flags (N new, B bestseller, F featured), description
PRODUCTS = [
    ("poncho", "Hand-Knit Fringe Poncho", "Knitwear", 3450, None, "Ivory", CLOTHES, "N", "An open-knit poncho with a soft V-neck and a hand-finished fringe."),
    ("blush-trouser", "Paperbag Waist Trouser", "Trousers & Skirts", 2650, 2150, "Blush", CLOTHES, "", "Relaxed trousers with a gathered waist, patch pockets and cuffed ankles."),
    ("burgundy-dress", "Corduroy Button Midi Dress", "Dresses", 4250, None, "Burgundy", CLOTHES, "NB", "A fine-cord midi with a buttoned placket and a full, gathered skirt."),
    ("silk-saree", "Zari Border Silk Saree", "Sarees", 12800, None, "Plum", None, "BF", "A deep plum saree finished with a broad woven gold border."),
    ("salwar-kameez", "Embroidered Salwar Kameez", "Salwar Kameez", 5650, None, "Green", CLOTHES, "N", "A richly patterned kameez paired with a flowing green dupatta."),
    ("ivory-anarkali", "Ivory Organza Anarkali", "Salwar Kameez", 9800, 8450, "Ivory", CLOTHES, "F", "A full-skirted anarkali with a sheer, delicately edged dupatta."),
    ("camel-coat", "Belted Wrap Coat", "Women's Coats", 8900, None, "Camel", CLOTHES, "NF", "A clean wrap silhouette with wide lapels and a self-tie belt."),
    ("plum-gown", "Off-Shoulder Evening Gown", "Dresses", 10500, None, "Plum", CLOTHES, "", "A sculpted off-shoulder gown for evenings that matter."),
    ("scarlet-gown", "High-Neck Draped Gown", "Dresses", 11900, 9900, "Scarlet", CLOTHES, "B", "A high-neck column dress with a dramatic floor-length drape."),
    ("floral-dress", "Rose Print Wrap Dress", "Dresses", 3950, None, "Ivory", CLOTHES, "N", "A fluid wrap dress scattered with painterly roses."),
    ("shirt-dress", "Striped Belted Shirt Dress", "Dresses", 3250, None, "Sky Blue", CLOTHES, "", "A breezy striped shirt dress with a contrast belt."),
    ("tangerine-sweat", "Relaxed Fleece Sweatshirt", "Tops & Tunics", 1950, None, "Tangerine", CLOTHES, "", "A soft, slightly oversized sweatshirt in a bright tangerine."),
    ("windowpane-suit", "Windowpane Three-Piece Suit", "Suits & Blazers", 18500, None, "Navy", CLOTHES, "BF", "A sharply cut three-piece in blue windowpane check."),
    ("check-blazer", "Midnight Check Blazer", "Suits & Blazers", 9500, None, "Navy", CLOTHES, "N", "A peak-lapel blazer in a subtle midnight check."),
    ("rosewood-overcoat", "Single-Breasted Overcoat", "Jackets & Coats", 11500, None, "Camel", CLOTHES, "NF", "A softly structured overcoat with notch lapels and a longer line."),
    ("terracotta-blazer", "Terracotta Casual Blazer", "Suits & Blazers", 7900, 6700, "Rust", CLOTHES, "", "An unlined blazer that dresses up a plain white tee."),
    ("white-shirt", "Classic Twill Dress Shirt", "Formal Shirts", 2450, None, "White", CLOTHES, "B", "A crisp spread-collar shirt in smooth cotton twill."),
    ("sky-shirt", "Tailored Oxford Shirt", "Formal Shirts", 2250, None, "Sky Blue", CLOTHES, "N", "A tailored oxford shirt in soft sky blue."),
    ("white-tee", "Heavyweight Cotton Tee", "T-Shirts", 950, None, "White", CLOTHES, "B", "A substantial crew-neck tee with a clean, regular fit."),
    ("khaki-chino", "Tapered Cotton Chino", "Trousers", 2350, 1890, "Sand", TROUSERS, "", "Comfortable stretch chinos with a neat, tapered leg."),
    ("rust-bomber", "Lightweight Bomber Jacket", "Jackets & Coats", 4650, None, "Rust", CLOTHES, "N", "A light bomber with ribbed trims and a sleeve pocket."),
    ("leather-biker", "Umber Biker Jacket", "Jackets & Coats", 13900, None, "Brown", CLOTHES, "F", "An asymmetric-zip biker jacket in warm umber."),
    ("navy-suit", "Slim Two-Piece Suit", "Suits & Blazers", 15500, 13200, "Navy", CLOTHES, "", "A modern slim-cut suit in saturated navy."),
    ("monk-strap", "Double Monk Strap Shoe", "Formal Shoes", 6900, None, "Brown", MENS_SHOES, "B", "Polished double monks with a cap toe and brass buckles."),
    ("tan-derby", "Burnished Plain-Toe Derby", "Formal Shoes", 5900, 4950, "Tan", MENS_SHOES, "", "Hand-burnished derbies that age beautifully."),
    ("nude-pump", "Pointed Stiletto Pump", "Heels", 4450, None, "Blush", WOMENS_SHOES, "NB", "A timeless pointed pump in a soft nude tone."),
    ("floral-stiletto", "Botanical Print Stiletto", "Heels", 4950, 3950, "Navy", WOMENS_SHOES, "", "A statement heel wrapped in a vivid botanical print."),
    ("black-boot", "Block Heel Ankle Boot", "Boots", 5450, None, "Black", WOMENS_SHOES, "N", "Pull-on ankle boots with elastic sides and a steady block heel."),
    ("emerald-derby", "Suede Brogue Derby", "Flats & Sandals", 4850, None, "Emerald", WOMENS_SHOES, "F", "Laceless derbies in emerald suede with brogue detailing."),
    ("sand-sneaker", "Two-Tone Court Trainer", "Trainers", 4250, None, "Sand", MENS_SHOES, "N", "Minimal court trainers in white and sand."),
    ("teal-satchel", "Structured Top-Handle Satchel", "Bags", 6850, None, "Teal", None, "NBF", "A structured satchel with a polished lock and rolled handle."),
    ("blush-chain-bag", "Chevron Chain Shoulder Bag", "Bags", 4950, 4200, "Blush", None, "", "A slim flap bag with an inlaid chevron and chain strap."),
    ("round-sunglasses", "Round Metal Sunglasses", "Sunglasses", 2150, None, "Gold", None, "NB", "Fine gold-tone frames with deep green lenses."),
    ("minimal-watch", "Slim Dial Leather Watch", "Watches", 5250, None, "Brown", None, "B", "A pared-back dial on a soft taupe strap."),
    ("pearl-necklace", "Classic Pearl Strand", "Necklaces", 3850, None, "Ivory", None, "", "A single strand of lustrous faux pearls with a jewelled clasp."),
    ("crescent-pendant", "Crescent Layered Pendant", "Necklaces", 1850, None, "Gold", None, "N", "Two fine chains carrying a crescent and a faceted blue stone."),
    ("rose-bracelet", "Scroll Crystal Bracelet", "Rings & Earrings", 2250, 1750, "Gold", None, "", "A rose-gold-tone bracelet of crystal-set scrolls."),
    ("leather-wallet", "Bifold Leather Wallet", "Wallets & Belts", 1650, None, "Brown", None, "B", "A slim bifold that softens with use."),
    ("leather-belt", "Saddle Stitch Belt", "Wallets & Belts", 1450, None, "Tan", TROUSERS, "", "A sturdy belt with contrast saddle stitching."),
    ("red-saree", "Festive Dotted Saree", "Sarees", 9450, None, "Scarlet", None, "NF", "A vivid red saree scattered with gold dots and edged in zari."),
    ("mint-saree", "Mint Jamdani-Style Saree", "Sarees", 7850, 6650, "Mint", None, "NB", "A cool mint drape with woven gold motifs."),
    ("salwar-full", "Printed Sharara Set", "Salwar Kameez", 6250, None, "Green", CLOTHES, "NF", "A bright printed kameez with a flared sharara and dupatta."),
    ("white-tunic", "Longline Cotton Tunic", "Tops & Tunics", 2450, None, "White", CLOTHES, "N", "An airy longline tunic with a tie cuff."),
    ("polka-skirt", "Polka Dot Wrap Skirt", "Trousers & Skirts", 2150, 1650, "Scarlet", CLOTHES, "", "A fluttering wrap skirt with bold dots."),
    ("blue-turtleneck", "Ribbed Roll-Neck Jumper", "Knitwear", 2850, None, "Sky Blue", CLOTHES, "NB", "A soft ribbed roll neck for cool mornings."),
    ("polo", "Classic Pique Polo", "Polos", 1290, None, "Coral|Green|Grey", CLOTHES, "NB", "A breathable pique polo in three easy colours."),
    ("folded-tees", "Everyday Crew Tee", "T-Shirts", 790, 590, "White|Black|Navy", CLOTHES, "", "A soft daily tee that keeps its shape."),
    ("rust-overshirt", "Snap Front Overshirt", "Jackets & Coats", 3950, None, "Rust", CLOTHES, "NF", "A warm overshirt with snap buttons and chest pockets."),
    ("denim-jacket", "Sherpa Collar Denim Jacket", "Jackets & Coats", 4850, 3950, "Denim", CLOTHES, "", "Washed denim with a cosy sherpa collar."),
    ("grey-hoodie", "Brushed Fleece Hoodie", "Hoodies", 2450, None, "Grey", CLOTHES, "N", "A midweight hoodie with a brushed inside."),
    ("black-suit", "Black Two-Piece Suit", "Suits & Blazers", 16500, None, "Black", CLOTHES, "", "A lean black suit for evenings and events."),
    ("kids-cardigan", "Smart Cardigan and Shorts Set", "Boys' Sets", 2350, None, "Navy", KIDS, "NF", "A neat cardigan, shirt and shorts for special days."),
    ("kids-track", "Colour Block Tracksuit", "Boys' Sets", 2150, 1750, "Green", KIDS, "B", "A zip-up tracksuit made for moving."),
    ("kids-polka", "Dotty Smock Top", "Girls' Dresses & Tops", 1250, None, "Ivory", KIDS, "NB", "A swingy smock with big friendly dots."),
    ("kids-dress", "Sunny Print Dress", "Girls' Dresses & Tops", 1450, 1150, "Mustard", KIDS, "", "A cheerful cotton dress with a playful print."),
    ("kids-polo", "Bright Cotton Polo", "Boys' Tops", 850, None, "Scarlet", KIDS, "N", "A bright polo that survives the playground."),
    ("kids-tee", "Plain Cotton Tee", "Boys' Tops", 550, None, "White", KIDS, "", "A soft plain tee for every day."),
    ("kids-rain", "Hooded Rain Coat", "Kids' Outerwear", 2650, None, "Mustard", KIDS, "N", "A hooded coat for puddles and drizzle."),
    ("baby-bear", "Bear Hooded Romper", "Baby Wear", 1850, None, "Brown", BABY, "NB", "A plush all-in-one with little bear ears."),
    ("baby-dungaree", "Strappy Romper Shorts", "Baby Wear", 1150, 890, "Mustard", BABY, "", "Soft romper shorts with crossover straps."),
    ("tan-boot", "Stacked Heel Boot", "Boots", 5850, 4850, "Tan", WOMENS_SHOES, "", "A warm tan ankle boot on a stacked heel."),
    ("teal-pump", "Two-Tone Court Shoe", "Heels", 4250, None, "Teal", WOMENS_SHOES, "F", "A rounded court shoe with a wood-look heel."),
    ("red-sandal", "Crossover Platform Sandal", "Flats & Sandals", 2950, None, "Burgundy", WOMENS_SHOES, "NB", "Crossover straps on a light platform sole."),
    ("grey-runner", "Mesh Runner", "Trainers", 3850, 2950, "Grey", MENS_SHOES, "", "A light, breathable everyday runner."),
    ("solitaire-ring", "Halo Solitaire Ring", "Rings & Earrings", 2950, None, "Silver", None, "", "A brilliant centre stone framed by a sparkling halo."),
    ("sapphire-earrings", "Sapphire Drop Earrings", "Rings & Earrings", 2750, None, "Silver", None, "F", "Vintage-inspired drops set with deep blue stones."),
]


class Command(BaseCommand):
    help = "Load demo products, categories and banners. For development only."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Delete the demo products, collections and banners")

    @transaction.atomic
    def handle(self, *args, clear=False, **options):
        if clear:
            Product.objects.filter(sku__startswith="DEMO-").delete()
            Collection.objects.all().delete()
            Banner.objects.all().delete()
            GalleryImage.objects.all().delete()
            Coupon.objects.filter(code="WELCOME10").delete()
            self.stdout.write("Demo content removed. Categories, sizes and colours were kept.")
            return
        if not settings.DEBUG:
            raise CommandError("Demo data can only be loaded while DEBUG=True.")
        if Product.objects.exists():
            raise CommandError("Products already exist, so nothing was added.")

        rng = random.Random(7)
        colors = {n: Color.objects.get_or_create(name=n, defaults={"hex_code": h})[0] for n, h in COLORS.items()}
        sizes = {n: Size.objects.get_or_create(name=n, defaults={"order": i})[0] for i, n in enumerate(SIZES)}
        subs = {}
        for order, (slug, (name, label, photo, second, text, children)) in enumerate(CATEGORIES.items()):
            parent, created = Category.objects.get_or_create(slug=slug, defaults={
                "name": name, "menu_label": label, "description": text, "order": order})
            if created:
                parent.image, parent.menu_image = self.photo(photo), self.photo(second)
                parent.save()
            for i, (group, child, trend) in enumerate(children, 1):
                subs[child], created = Category.objects.get_or_create(
                    name=child, parent=parent, defaults={"order": i, "group": group, "is_trending": bool(trend)})
                if created and trend:
                    subs[child].image = self.photo(trend)
                    subs[child].save()
        slug, group, name = HIDDEN
        Category.objects.get_or_create(name=name, parent=Category.objects.get(slug=slug), defaults={
            "group": group, "is_active": False})

        products = {}
        # Mixed order so the homepage shows every category, newest last.
        for n, row in enumerate(sorted(PRODUCTS, key=lambda r: rng.random()), 1):
            photo, name, sub, price, sale, color, size_names, flags, text = row
            item = products[photo] = Product.objects.create(
                name=name, sku=f"DEMO-{n:03}", category=subs[sub], price=Decimal(price), discount_price=sale,
                description=text, details="Demo product. Replace with the real fabric and care details.",
                is_new_arrival="N" in flags, is_bestseller="B" in flags, is_featured="F" in flags)
            ProductImage.objects.create(product=item, image=self.photo(photo), alt_text=name, order=1)
            ProductImage.objects.create(product=item, image=self.photo(photo, zoom=True),
                                        alt_text=f"{name}, detail", order=2)
            for shade in color.split("|"):
                for size in size_names or [None]:
                    variant = ProductVariant.objects.create(product=item, color=colors[shade], size=sizes.get(size))
                    Inventory.objects.filter(variant=variant).update(quantity=rng.randint(4, 20))
        from apps.stock.services import reconcile_all
        reconcile_all()  # record the demo stock in the stock history (main warehouse)

        for order, (name, text, photo, members) in enumerate([
            ("Winter Edit", "Layers for cool mornings and late evenings.", "blue-turtleneck",
             ["blue-turtleneck", "rust-overshirt", "denim-jacket", "grey-hoodie", "camel-coat", "poncho",
              "rosewood-overcoat", "rust-bomber", "leather-biker", "kids-rain", "baby-bear", "tan-boot"]),
            ("Festive Wardrobe", "Colour, shimmer and drape.", "mint-saree",
             ["red-saree", "mint-saree", "silk-saree", "salwar-full", "salwar-kameez", "ivory-anarkali", "black-suit",
              "kids-cardigan", "sapphire-earrings", "pearl-necklace"]),
            ("Desk to Dinner", "Sharp pieces that stay out late.", "check-blazer",
             ["check-blazer", "windowpane-suit", "navy-suit", "white-shirt", "sky-shirt", "burgundy-dress",
              "nude-pump", "monk-strap", "teal-satchel", "minimal-watch"]),
        ]):
            collection = Collection.objects.create(name=name, description=text, image=self.photo(photo), order=order)
            collection.products.set(products[m] for m in members)

        for order, (place, eyebrow, title, text, button, link, photo, tone) in enumerate([
            ("hero", "Festive wardrobe", "Made to be celebrated", "Sarees and sharara sets in colours that arrive before you do.", "Shop festive", "/collections/festive-wardrobe/", "hero-festive", "light"),
            ("hero", "Winter collection", "Winter, warmed up", "Overshirts, denim and knits for cooler days.", "Shop winter", "/collections/winter-edit/", "hero-winter", "light"),
            ("hero", "Kids", "Big jumps, tough seams", "Clothes that keep up with them.", "Shop kids", "/shop/kids/", "hero-kids", "light"),
            ("editorial", "For her", "The saree season", "", "Shop sarees", "/shop/women/?sub=sarees", "red-saree", "light"),
            ("editorial", "For him", "Black, only sharper", "", "Shop tailoring", "/shop/men/?sub=suits-blazers", "black-suit", "light"),
            ("promo", "Outerwear", "Coats with presence", "Strong collars, rich colour, clean lines.", "Shop coats", "/shop/women/?sub=womens-coats", "hero-woman", "dark"),
        ]):
            Banner.objects.create(placement=place, eyebrow=eyebrow, title=title, subtitle=text, button_text=button,
                                  link=link, image=self.photo(photo), text_tone=tone, order=order)
        for order, (photo, alt) in enumerate([
            ("editorial-pink", "Organza sleeves in a golden field"), ("leather-biker", "Umber biker jacket"),
            ("flatlay", "Everyday accessories"), ("rosewood-overcoat", "Single-breasted overcoat"),
            ("lace-rack", "Lace and knit on the rail"), ("salwar-kameez", "Embroidered kameez"),
        ]):
            GalleryImage.objects.create(image=self.photo(photo), alt_text=alt, order=order)
        Coupon.objects.get_or_create(code="WELCOME10", defaults={
            "value": 10, "min_order": 2000, "max_discount": 1000, "once_per_customer": True})
        self.stdout.write(self.style.SUCCESS(f"Added {len(products)} demo products and coupon WELCOME10."))

    @staticmethod
    def photo(name, zoom=False):
        path = settings.BASE_DIR / "demo_assets" / f"{name}.jpg"
        if not zoom:
            return ContentFile(path.read_bytes(), name=path.name)
        im = Image.open(path)
        w, h = im.size
        buf = io.BytesIO()
        im.crop((int(w * .2), int(h * .22), int(w * .8), int(h * .82))).save(buf, "JPEG", quality=88)
        return ContentFile(buf.getvalue(), name="detail.jpg")
