"""The move from a fashion shop to the multi-category marketplace: what is deleted, what must survive."""
import io
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from PIL import Image

from apps.accounts.models import User
from apps.cart.models import WishlistItem
from apps.catalog.management.commands import reshape_catalogue as reshape
from apps.catalog.models import Category, Collection, Product, ProductImage, ProductVariant
from apps.core import home_sections
from apps.core.models import Banner, GalleryImage
from apps.core.site import clear as clear_site_cache, load_settings
from apps.marketplace import menu
from apps.marketplace.models import Conversation
from apps.orders.models import Order, OrderItem

from .test_store import StoreTestCase


def png(name="p.png"):
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (120, 130, 140)).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), "image/png")


def run(*args):
    out = io.StringIO()
    call_command("reshape_catalogue", *args, stdout=out)
    return out.getvalue()


class ReshapeTestCase(StoreTestCase):
    """The old shop as it is today: self.product ("Silk Dress") sits in Women."""

    def setUp(self):
        super().setUp()
        self.women.name = "Women's Fashion"
        self.women.save()
        top = {slug: Category.objects.create(name=name, slug=slug) for slug, name in [
            ("men", "Men's Fashion"), ("kids", "Kids"), ("footwear", "Footwear"), ("accessories", "Accessories"),
            ("consumer-electronics", "Consumer Electronics"), ("jewelry-watches", "Jewelry & Watches"),
            ("mobile-phones-accessories", "Mobile Phones & Accessories"), ("computers-laptops", "Computers & Laptops"),
            ("automotive-accessories", "Automotive Accessories"), ("home-garden", "Home & Garden"),
            ("luggage-bags-cases", "Luggage, Bags & Cases")]}
        sub = {slug: Category.objects.create(name=name, slug=slug, parent=top[parent]) for slug, name, parent in [
            ("jackets-coats", "Jackets & Coats", "men"), ("baby-wear", "Baby Wear", "kids"),
            ("trainers", "Trainers", "footwear"), ("bags", "Bags", "accessories"),
            ("wallets-belts", "Wallets & Belts", "accessories"), ("sunglasses", "Sunglasses", "accessories"),
            ("watches", "Watches", "accessories"), ("necklaces", "Necklaces", "accessories"),
            ("rings-earrings", "Rings & Earrings", "accessories")]}
        self.saree_cat = Category.objects.create(name="Sarees", slug="sarees", parent=self.women)
        made = {}
        for slug, name in [("jackets-coats", "Biker Jacket"), ("baby-wear", "Romper"), ("necklaces", "Pendant"),
                           ("rings-earrings", "Hoops"), ("trainers", "Mesh Runner"), ("bags", "Satchel"),
                           ("wallets-belts", "Bifold Wallet"), ("sunglasses", "Round Sunglasses"),
                           ("watches", "Slim Watch")]:
            made[slug] = Product.objects.create(name=name, sku=f"S-{slug}", category=sub[slug], price=900)
            ProductVariant.objects.create(product=made[slug])
        self.made = made
        self.dress_photo = ProductImage.objects.create(product=self.product, image=png())
        self.jacket_photo = ProductImage.objects.create(product=made["jackets-coats"], image=png())
        self.shoe_photo = ProductImage.objects.create(product=made["trainers"], image=png())
        Banner.objects.create(title="The saree season", link="/shop/women/?sub=sarees", image=png())
        Banner.objects.create(title="Gadget week", link="/shop/consumer-electronics/", image=png())
        festive = Collection.objects.create(name="Festive Wardrobe", slug="festive-wardrobe", image=png())
        festive.products.add(self.product, made["bags"])
        GalleryImage.objects.create(image=png(), alt_text="Embroidered kameez")
        GalleryImage.objects.create(image=png(), alt_text="Everyday accessories")
        site = load_settings()
        site.brand_name, site.slogan = "FASHION STORE", "Everyday style for all of Bangladesh"
        site.home_sections = home_sections.default()
        site.save()
        clear_site_cache()
        self.customer = User.objects.create_user("buyer@example.com", "x")
        WishlistItem.objects.create(user=self.customer, product=made["trainers"])
        WishlistItem.objects.create(user=self.customer, product=self.product)
        self.set_stock(5)
        self.sold = self.order()  # a real order for the Silk Dress, through the checkout
        # A buyer asked about the jacket: the conversation keeps its own copy of the product photo.
        self.chat = Conversation.objects.create(buyer=self.customer, subject="Jacket", product=made["jackets-coats"],
                                                product_name="Biker Jacket", product_image=self.jacket_photo.image.name)


class DryRunTests(ReshapeTestCase):
    def test_without_apply_nothing_changes(self):
        before = (Product.objects.count(), Category.objects.count(), Banner.objects.count())
        out = run()
        self.assertIn("Dry run: nothing changed", out)
        self.assertIn("Silk Dress", out)
        self.assertEqual((Product.objects.count(), Category.objects.count(), Banner.objects.count()), before)
        self.assertTrue(default_storage.exists(self.dress_photo.image.name))

    def test_refuses_when_a_department_to_remove_has_products(self):
        Product.objects.create(name="Garden Hose", sku="G-1", category=Category.objects.get(slug="home-garden"), price=1)
        with self.assertRaises(CommandError):
            run("--apply")
        self.assertTrue(Product.objects.filter(name="Silk Dress").exists())


class ApplyTests(ReshapeTestCase):
    def setUp(self):
        super().setUp()
        run("--apply")

    def test_clothing_and_jewellery_are_deleted(self):
        names = set(Product.objects.values_list("name", flat=True))
        self.assertFalse(names & {"Silk Dress", "Biker Jacket", "Romper", "Pendant", "Hoops"})
        self.assertFalse(Category.objects.filter(slug__in=["women", "men", "kids", "sarees", "jackets-coats",
                                                           "necklaces", "rings-earrings", "home-garden",
                                                           "luggage-bags-cases"]).exists())
        self.assertEqual(list(Banner.objects.values_list("title", flat=True)), ["Gadget week"])
        self.assertFalse(Collection.objects.exists())
        self.assertEqual(list(GalleryImage.objects.values_list("alt_text", flat=True)), ["Everyday accessories"])

    def test_the_four_permanent_departments_keep_every_product(self):
        expected = {
            "Shoes & Footwear": ("footwear", {"Mesh Runner"}),
            "Bags & Travel Accessories": ("accessories", {"Satchel", "Bifold Wallet", "Round Sunglasses"}),
            "Watches & Wearables": ("watches-wearables", {"Slim Watch"}),
            "Smart Gadgets & Electronics": ("smart-gadgets-electronics", set()),
        }
        for name, (slug, products) in expected.items():
            cat = Category.objects.get(name=name, parent=None)
            self.assertEqual((cat.slug, cat.is_active), (slug, True))
            found = Product.objects.filter(category__in=[cat, *cat.children.all()]).values_list("name", flat=True)
            self.assertEqual(set(found), products, name)
        self.assertEqual(Category.objects.get(slug="watches").parent.slug, "watches-wearables")
        self.assertFalse(Category.objects.filter(group__in=reshape.OLD_MENU_HEADINGS).exists())
        self.assertEqual(self.client.get("/shop/footwear/").status_code, 200)  # old address still works

    def test_all_new_departments_exist_and_open(self):
        names = {n for n, *_ in reshape.NEW} | {"Mobile Phones & Accessories", "Computer Accessories",
                                                 "Car & Automotive Gadgets"}
        self.assertEqual(len(names), 16)
        for name in names:
            cat = Category.objects.get(name=name, parent=None)
            self.assertEqual(self.client.get(cat.get_absolute_url()).status_code, 200, name)
        self.assertEqual(Category.objects.filter(parent=None).count(), 20)

    def test_orders_customers_and_conversations_are_kept(self):
        order = Order.objects.get(pk=self.sold.pk)
        item = OrderItem.objects.get(order=order)
        self.assertEqual((item.name, item.product, item.variant), ("Silk Dress", None, None))
        self.assertEqual(order.total, self.sold.total)
        self.assertTrue(User.objects.filter(email="buyer@example.com").exists())
        chat = Conversation.objects.get(pk=self.chat.pk)
        self.assertEqual((chat.product, chat.product_name), (None, "Biker Jacket"))
        self.assertEqual(list(WishlistItem.objects.values_list("product__name", flat=True)), ["Mesh Runner"])

    def test_only_unused_photos_are_removed(self):
        self.assertFalse(default_storage.exists(self.dress_photo.image.name))
        self.assertTrue(default_storage.exists(self.shoe_photo.image.name))
        self.assertTrue(default_storage.exists(self.jacket_photo.image.name))  # the conversation still shows it

    def test_brand_text_is_updated_only_where_unchanged(self):
        site = load_settings()
        self.assertEqual(site.brand_name, "AVENZO")
        self.assertNotIn("style", site.slogan.lower())

    def test_running_again_changes_nothing(self):
        before = list(Category.objects.order_by("pk").values_list("pk", "name", "slug", "parent_id"))
        out = run("--apply")
        self.assertIn("products: 0", out)
        self.assertEqual(list(Category.objects.order_by("pk").values_list("pk", "name", "slug", "parent_id")), before)

    def test_storefront_shows_no_clothing(self):
        cache.clear()
        visitor = Client()  # a new visitor: no "added to your bag" message left over from the test order
        for url in ["/", "/search/?q=dress", "/new-arrivals/", "/popular/"]:
            page = visitor.get(url).content.decode()
            for name in ["Silk Dress", "Biker Jacket", "Romper", "Women&#x27;s Fashion", "Men&#x27;s Fashion"]:
                self.assertNotIn(name, page, url)
        home = visitor.get("/").content.decode()
        for name in ["Shoes &amp; Footwear", "Bags &amp; Travel Accessories"]:  # departments with products
            self.assertIn(name, home)
        self.assertNotIn("Smart Gadgets &amp; Electronics", home)  # nothing to sell in it yet


class HomepageRowTests(ReshapeTestCase):
    def setUp(self):
        super().setUp()
        run("--apply")
        cache.clear()
        from .layout import switch_on
        switch_on("market_trending", "market_new", "market_mobile", "market_watches", "market_computers", "market_smarthome", "market_audio", "market_power", "market_travel", "market_grid", "market_wholesale", "market_dropship")
        power = Category.objects.get(slug="power-banks-chargers")
        self.gadget = Product.objects.create(name="Pocket Power Bank", sku="PB-1", category=power, price=1200,
                                             is_featured=True, is_new_arrival=True)
        ProductVariant.objects.create(product=self.gadget)

    def section(self, page, heading_id):
        start = page.index(f'id="{heading_id}"')
        return page[start:page.index("</section>", start)]

    def test_department_rows_hold_only_their_own_products(self):
        page = self.client.get("/").content.decode()
        power = self.section(page, "row-market_power")
        self.assertIn("Pocket Power Bank", power)
        self.assertIn("Pocket Power Bank", self.section(page, "row-market_new"))
        self.assertNotIn('id="row-market_audio"', page)  # nothing published in that department
        # The gadget rows hold gadgets only; shoes, bags and the classic watch are in More Products (Load more).
        from apps.marketplace.selectors import grid_page
        catalogue = [p.name for n in range(1, grid_page(1).paginator.num_pages + 1) for p in grid_page(n)]
        rows = "".join(self.section(page, f"row-{key}") for key in ("market_power", "market_new"))
        for name in ("Mesh Runner", "Slim Watch", "Satchel"):
            self.assertNotIn(name, rows)
            self.assertTrue(any(name in found for found in catalogue), name)
            self.assertEqual(self.client.get(Product.objects.get(name__contains=name).get_absolute_url()).status_code, 200)

    def test_shoe_and_bag_rows_can_be_switched_back_on(self):
        site = load_settings()
        site.home_sections = [{"key": s["key"], "on": s["on"] or s["key"] in ("market_shoes", "market_bags")}
                              for s in home_sections.default()]
        site.save()
        clear_site_cache()
        page = self.client.get("/").content.decode()
        shoes = self.section(page, "row-market_shoes")
        self.assertIn("Mesh Runner", shoes)
        self.assertNotIn("Pocket Power Bank", shoes)
        self.assertIn("Satchel", self.section(page, "row-market_bags"))

    def test_rows_without_real_data_are_hidden(self):
        WishlistItem.objects.all().delete()
        page = self.client.get("/").content.decode()
        # Nobody has ordered or saved a remaining product, nothing is dropshipped.
        for heading in ["row-market_trending", "row-market_dropship", "row-market_wholesale"]:
            self.assertNotIn(f'id="{heading}"', page)
        WishlistItem.objects.create(user=self.customer, product=self.gadget)
        self.assertIn("Pocket Power Bank", self.section(self.client.get("/").content.decode(), "row-market_trending"))

    def test_owner_can_switch_a_row_off(self):
        site = load_settings()
        site.home_sections = [s if s["key"] != "market_power" else {"key": "market_power", "on": False}
                              for s in home_sections.default()]
        site.save()
        clear_site_cache()
        self.assertNotIn('id="row-market_power"', self.client.get("/").content.decode())


class MenuIconTests(StoreTestCase):
    def test_every_department_has_a_matching_icon_file(self):
        expected = {
            "Smart Gadgets & Electronics": "zap", "Shoes & Footwear": "footprints",
            "Bags & Travel Accessories": "luggage", "Watches & Wearables": "watch",
            "Mobile Phones & Accessories": "smartphone", "Wireless Earbuds & Headphones": "headphones",
            "Computer Accessories": "laptop", "Gaming Accessories": "gamepad-2",
            "Cameras & Photography": "camera", "Drones & RC Gadgets": "plane", "Smart Home Devices": "house",
            "Bluetooth Speakers": "speaker", "Power Banks & Chargers": "battery-charging",
            "LED & Lighting": "lightbulb", "Car & Automotive Gadgets": "car", "Kitchen Gadgets": "cooking-pot",
            "Travel Gadgets": "globe", "Security Cameras": "cctv", "Projectors": "projector",
            "Innovative Consumer Products": "sparkles",
        }
        icons = Path(settings.BASE_DIR) / "static" / "icons"
        for name, icon in expected.items():
            self.assertEqual(menu.icon_for(name), icon, name)
            self.assertTrue((icons / f"{icon}.svg").exists(), icon)
