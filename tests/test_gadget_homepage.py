"""Store homepage: banner slider, shortcuts, category circles, deals, the catalogue with Load more, the footer, the
staff checklist, card stock status, the product import with photos, and the bundled category photos.
Run with: python manage.py test tests.test_gadget_homepage"""
import io
import zipfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.catalog.models import Category, Product, ProductVariant
from apps.core import home_sections
from apps.core.site import clear as clear_site_cache, load_settings
from apps.marketplace import menu
from apps.marketplace.selectors import grid_page

from .layout import switch_on
from .test_catalogue_reshape import ReshapeTestCase, run


def jpeg_bytes(colour=(30, 90, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), colour).save(buf, "JPEG")
    return buf.getvalue()


def photo_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return SimpleUploadedFile("photos.zip", buf.getvalue(), "application/zip")


def csv_file(text):
    return SimpleUploadedFile("products.csv", text.encode("utf-8"), "text/csv")


class GadgetCase(ReshapeTestCase):
    def setUp(self):
        super().setUp()
        run("--apply")
        cache.clear()
        clear_site_cache()
        self.admin = User.objects.create_superuser("admin@example.com", "x")

    def gadget(self, name, slug, **extra):
        product = Product.objects.create(name=name, sku=name.upper().replace(" ", "-")[:20],
                                         category=Category.objects.get(slug=slug), price=1500, **extra)
        ProductVariant.objects.create(product=product)
        return product


class HomepageTests(GadgetCase):
    def setUp(self):
        super().setUp()
        switch_on("shop_shortcuts")

    def page(self):
        return self.client.get("/").content.decode()

    def section(self, page, section_id):
        start = page.index(f'id="{section_id}"')
        return page[start:page.index("</section>", start)]

    def test_store_catalogue_keeps_shoes_bags_and_watches(self):
        self.gadget("Pocket Fan", "travel-gadgets")
        page = self.page()
        self.assertIn("Pocket Fan", self.section(page, "catalogue"))
        names = {p.name for n in range(1, 30) for p in grid_page(n)}
        for name in ("Pocket Fan", "Mesh Runner"):  # gadgets and shoes all belong to the store
            self.assertTrue(any(name in found for found in names), name)
        for old in ('id="row-market_power"', "Find gadgets, electronics"):
            self.assertNotIn(old, page)

    def test_deals_show_only_with_a_genuine_sale_price_and_come_last_in_more_products(self):
        self.assertNotIn('id="shop_deals"', self.page())  # no discount yet: no Offers heading
        deal = self.gadget("Neck Fan", "travel-gadgets", discount_price=1200)
        page = self.page()
        self.assertIn("Neck Fan", self.section(page, "shop_deals"))
        self.assertIn("% Off</span>", self.section(page, "shop_deals"))  # the saving, under the sale price
        self.assertNotIn("Neck Fan", self.section(page, "catalogue"))
        self.assertIn("More Products", page)
        self.assertEqual(page.count(f'data-product="{deal.pk}"'), 1)
        last = grid_page(grid_page(1).paginator.num_pages)
        self.assertEqual(list(last)[-1], deal)  # the sliders' products follow after all the others

    def test_load_more_pages_never_repeat_a_product(self):
        for n in range(30):  # five offers: one more than fits beside the photo panel
            self.gadget(f"Cable {n}", "mobile-phones-accessories", **({"discount_price": 900} if n < 5 else {}))
        first = self.section(self.page(), "catalogue")
        self.assertIn("Load More Products", first)
        ids = [chunk.split('"')[0] for chunk in first.split('data-product="')[1:]]
        url = reverse("marketplace:grid") + "?page=2"
        while url:
            more = self.client.get(url, HTTP_X_REQUESTED_WITH="fetch").content.decode()
            ids += [chunk.split('"')[0] for chunk in more.split('data-product="')[1:]]
            url = more.split('data-next href="')[1].split('"')[0].replace("&amp;", "&") if "data-next" in more else None
        published = Product.objects.visible().count()
        self.assertEqual(len(ids), published)
        self.assertEqual(len(set(ids)), published)

    def test_shortcuts_only_promise_what_the_store_settings_back(self):
        site = load_settings()
        site.free_delivery_over = 0
        site.save()
        clear_site_cache()
        page = self.page()
        strip = page[page.index("sh-shortcuts"):page.index("</nav>", page.index("sh-shortcuts"))]
        self.assertNotIn("Free delivery", strip)
        self.assertNotIn("Smart Home<", strip)  # no smart home product published yet
        self.gadget("Smart Plug", "smart-home-devices")
        site.free_delivery_over = 3000
        site.save()
        clear_site_cache()
        page = self.page()
        strip = page[page.index("sh-shortcuts"):page.index("</nav>", page.index("sh-shortcuts"))]
        self.assertIn("Smart Home<", strip)
        self.assertIn("On orders over", strip)

    def test_card_shows_stock_status(self):
        product = self.gadget("Smart Bulb", "led-lighting", is_new_arrival=True)
        variant = product.variants.get()
        from apps.stock import services as stock
        self.assertIn("Sold out</span>", self.page())
        stock.adjust(variant, 3, stock.R.OPENING)
        self.assertNotIn("Sold out", self.page().split(f'data-product="{product.pk}"')[1].split("</article>")[0])
        # The category page uses the same card: sold out shows on the photo and disables both buttons.
        listing = self.client.get(product.category.get_absolute_url()).content.decode()
        card = listing.split(f'data-product="{product.pk}"')[1].split("</article>")[0]
        self.assertNotIn("Sold out", card)
        self.assertNotIn(" disabled", card)
        stock.adjust(variant, -3, stock.R.COUNT)
        card = self.client.get(product.category.get_absolute_url()).content.decode().split(
            f'data-product="{product.pk}"')[1].split("</article>")[0]
        self.assertIn('<span class="pcard__flag">Sold out</span>', card)
        self.assertEqual(card.count(" disabled>"), 2)

    def test_option_products_ask_for_the_option_instead_of_adding_blindly(self):
        product = self.gadget("Phone Case", "mobile-phones-accessories")
        from apps.catalog.models import Size
        product.variants.update(size=Size.objects.create(name="Small"))
        ProductVariant.objects.create(product=product, size=Size.objects.create(name="Large"))
        picker = self.client.get(reverse("catalog:size_picker", args=[product.slug]))
        self.assertContains(picker, 'data-group="Size"', count=2)
        self.assertContains(picker, 'name="variant" value=""')

    def test_staff_see_what_the_homepage_is_waiting_for(self):
        from apps.core.models import Banner
        Banner.objects.all().delete()  # test database only
        self.client.force_login(self.admin)
        self.assertIn("No promotional banner is live", self.page())
        self.client.logout()
        self.assertNotIn("No promotional banner is live", self.page())

    def test_a_layout_saved_before_the_store_homepage_is_replaced_by_the_new_default(self):
        site = load_settings()
        site.home_sections = [{"key": "market_power", "on": True}, {"key": "market_grid", "on": True}]
        site.save()
        clear_site_cache()
        self.assertEqual(home_sections.clean(site.home_sections), home_sections.default())
        enabled = home_sections.enabled(site.home_sections)
        self.assertEqual(enabled[:3], ["shop_hero", "shop_categories", "shop_sizes"])
        self.assertNotIn("market_power", enabled)


class BannerSliderTests(GadgetCase):
    def setUp(self):
        super().setUp()
        from apps.core.models import Banner
        Banner.objects.all().delete()  # test database only: start without the fixture banners

    def banner(self, title, **extra):
        from apps.core.models import Banner
        return Banner.objects.create(title=title, link="/sale/", image=SimpleUploadedFile("b.jpg", jpeg_bytes(), "image/jpeg"),
                                     **extra)

    def test_live_banners_show_in_order_with_controls(self):
        from django.utils import timezone
        from datetime import timedelta
        self.banner("Second", order=2)
        self.banner("First", order=1, mobile_image=SimpleUploadedFile("m.jpg", jpeg_bytes(), "image/jpeg"))
        self.banner("Later", starts_at=timezone.now() + timedelta(days=1))
        self.banner("Over", ends_at=timezone.now() - timedelta(minutes=1))
        self.banner("Hidden", is_active=False)
        page = self.client.get("/").content.decode()
        hero = page[page.index("data-hero-slider"):page.index("</section>", page.index("data-hero-slider"))]
        self.assertLess(hero.index("First"), hero.index("Second"))
        for gone in ("Later", "Over", "Hidden"):
            self.assertNotIn(gone, hero)
        self.assertIn('media="(max-width: 650px)"', hero)  # the mobile picture
        self.assertIn('data-duration="5400" data-autoplay', hero)
        self.assertEqual(hero.count("data-hs-to="), 2)
        self.assertEqual(hero.count('fetchpriority="high"'), 1)  # the first background
        self.assertIn("<h2>First</h2>", hero)
        self.assertEqual(hero.count("inert"), 1)  # only the slide on show can be reached
        self.assertEqual(page.count("<h1"), 1)

    def test_autoplay_can_be_switched_off_and_a_single_banner_has_no_controls(self):
        self.banner("Only one")
        page = self.client.get("/").content.decode()
        self.assertNotIn("data-hs-go", page)
        self.banner("Two")
        site = load_settings()
        site.hero_autoplay = False
        site.save()
        clear_site_cache()
        page = self.client.get("/").content.decode()
        self.assertIn("data-hs-go", page)
        self.assertNotIn("data-autoplay", page)

    def test_banner_with_its_own_words_uses_the_title_as_picture_text(self):
        self.banner("Eid sale on everything", text_tone="none")
        page = self.client.get("/").content.decode()
        self.assertIn('class="hs-cover" href="/sale/" aria-label="Eid sale on everything"', page)
        self.assertNotIn("<h2>Eid sale on everything</h2>", page)


class CirclesAndFooterTests(GadgetCase):
    def circles(self):
        menu.clear()
        return [c["name"] for c in menu.category_menu()["for_you"]]

    def picture(self, slug):
        category = Category.objects.get(slug=slug)
        category.image = SimpleUploadedFile(f"{slug}.jpg", jpeg_bytes(), "image/jpeg")
        category.save()

    def test_circles_are_categories_with_products_and_a_picture_in_admin_order(self):
        for slug in ("drones-rc-gadgets", "projectors", "kitchen-gadgets"):
            self.picture(slug)
        self.gadget("Mini Drone", "drones-rc-gadgets")
        self.gadget("Rice Cooker", "kitchen-gadgets")
        menu.clear()
        names = self.circles()
        self.assertIn("Drones", names)
        self.assertIn("Kitchen Gadgets", names)
        orders = {c.slug: c.order for c in Category.objects.filter(parent=None)}
        picked = [c["slug"] for c in menu.category_menu()["for_you"] if "slug" in c]
        self.assertEqual(picked, sorted(picked, key=lambda slug: orders[slug]))
        self.assertNotIn("Projectors", names)  # a picture, but nothing to sell yet

    def test_ticking_trending_chooses_the_circles(self):
        for slug in ("drones-rc-gadgets", "kitchen-gadgets"):
            self.picture(slug)
            self.gadget(f"Item {slug}"[:18], slug)
        Category.objects.update(is_trending=False)
        menu.clear()
        self.assertIn("Kitchen Gadgets", self.circles())
        category = Category.objects.get(slug="drones-rc-gadgets")
        category.is_trending = True
        category.save()
        self.assertEqual(self.circles(), ["Drones"])

    def test_footer_shows_real_contact_details_and_only_working_payment_methods(self):
        site = load_settings()
        site.contact_phone, site.contact_email = "+880 1XXX-XXXXXX", "hello@example.com"
        site.save()
        clear_site_cache()
        page = self.client.get("/").content.decode()
        footer = page[page.index('<footer class="mk-footer">'):]
        self.assertNotIn("1XXX", footer)
        self.assertNotIn("example.com", footer)
        self.assertIn("Cash on Delivery", footer)
        self.assertNotIn("Get the app", footer)
        self.assertNotIn("Request a quotation", footer)
        site.contact_phone, site.contact_email = "+880 1712-345678", "care@shop.com.bd"
        site.play_store_url = "https://play.google.com/store/apps/details?id=bd.shop"
        site.save()
        clear_site_cache()
        footer = self.client.get("/").content.decode().split('<footer class="mk-footer">')[1]
        for text in ("+880 1712-345678", "care@shop.com.bd", "Get the app", "Google Play"):
            self.assertIn(text, footer)

    def test_an_empty_brand_name_falls_back_to_store(self):
        site = load_settings()
        site.brand_name = ""
        site.save()
        clear_site_cache()
        page = self.client.get("/").content.decode()
        self.assertIn('<span class="st-word">Store</span>', page)
        self.assertIn("&copy; ", page)
        self.assertIn("Store. All rights reserved.", page)


class ImportTests(GadgetCase):
    HEAD = "sku,name,category,price,status,moq,stock,images,new_arrival\n"

    def post(self, rows, files=None, check_only=False):
        self.client.force_login(self.admin)
        data = {"file": csv_file(self.HEAD + rows)}
        if files is not None:
            data["photos"] = photo_zip(files)
        if check_only:
            data["check_only"] = "1"
        return self.client.post(reverse("dashboard:products_import"), data)

    def test_import_creates_products_with_photos_stock_and_moq(self):
        files = {f"shots/pb-{i}.jpg": jpeg_bytes((i * 30, 40, 90)) for i in range(1, 6)}
        rows = "PB-20K,20000 mAh Power Bank,Power Banks & Chargers,2450,active,2,40," \
               "pb-1.jpg|pb-2.jpg|pb-3.jpg|pb-4.jpg|pb-5.jpg,yes\n"
        self.assertContains(self.post(rows, files, check_only=True), "5 photos")
        self.assertFalse(Product.objects.filter(sku="PB-20K").exists())
        self.assertContains(self.post(rows, files), "5 photos added")
        product = Product.objects.get(sku="PB-20K")
        self.assertEqual((product.moq, product.stock, product.images.count()), (2, 40, 5))
        self.assertEqual([i.order for i in product.images.all()], [0, 1, 2, 3, 4])
        with product.images.first().image.open("rb") as fh:  # the first file named is the main photo
            self.assertLess(abs(Image.open(fh).convert("RGB").getpixel((30, 30))[0] - 30), 12)
        switch_on("shop_catalogue")
        page = self.client.get("/").content.decode()
        row = page[page.index('id="catalogue"'):]
        self.assertIn("20000 mAh Power Bank", row)
        listing = self.client.get(product.category.get_absolute_url()).content.decode()
        self.assertEqual(listing.split(f'data-product="{product.pk}"')[1].split("</article>")[0].count('class="loop__slide"'), 5)

    def test_bad_rows_save_nothing(self):
        files = {"ok.jpg": jpeg_bytes(), "fake.jpg": b"<html>not an image</html>"}
        rows = ("A-1,Earbuds,Wireless Earbuds & Headphones,1800,active,1,5,ok.jpg,no\n"
                "A-2,Speaker,Bluetooth Speakers,2200,active,1,5,fake.jpg|missing.jpg,no\n")
        response = self.post(rows, files)
        self.assertContains(response, "is not a JPG, PNG or WebP image")
        self.assertContains(response, "is not in the ZIP file")
        self.assertFalse(Product.objects.filter(sku__in=["A-1", "A-2"]).exists())

    def test_at_most_eight_photos_and_a_zip_is_needed(self):
        names = "|".join(f"p{i}.jpg" for i in range(9))
        response = self.post(f"B-1,Hub,Computer Accessories,900,draft,1,0,{names},no\n",
                             {f"p{i}.jpg": jpeg_bytes() for i in range(9)})
        self.assertContains(response, "at most 8 photos per product")
        self.assertContains(self.post("B-2,Hub,Computer Accessories,900,draft,1,0,p1.jpg,no\n"),
                            "no ZIP file of photos was uploaded")

    def test_updating_a_product_adds_photos_after_the_existing_ones_and_keeps_stock(self):
        self.post("C-1,Dash Cam,Car & Automotive Gadgets,3900,draft,1,7,a.jpg,no\n", {"a.jpg": jpeg_bytes()})
        response = self.post("C-1,,,,,,99,b.jpg,\n", {"b.jpg": jpeg_bytes((200, 0, 0))})
        self.assertContains(response, "stock is only set for new products")
        product = Product.objects.get(sku="C-1")
        self.assertEqual((product.stock, product.images.count(), product.status), (7, 2, "draft"))
        self.assertEqual([i.order for i in product.images.all()], [0, 1])

    def test_import_needs_product_permissions(self):
        clerk = User.objects.create_user("clerk@example.com", "x", is_staff=True)
        self.client.force_login(clerk)
        self.assertEqual(self.client.get(reverse("dashboard:products_import")).status_code, 403)


class CategoryPhotoTests(GadgetCase):
    def test_bundled_photos_fill_only_categories_without_one(self):
        earbuds = Category.objects.get(slug="wireless-earbuds-headphones")
        earbuds.image = SimpleUploadedFile("own.jpg", jpeg_bytes(), "image/jpeg")
        earbuds.save()
        own = earbuds.image.name
        out = io.StringIO()
        call_command("category_photos", stdout=out)  # dry run
        self.assertFalse(Category.objects.get(slug="drones-rc-gadgets").image)
        call_command("category_photos", "--apply", stdout=out)
        self.assertTrue(Category.objects.get(slug="drones-rc-gadgets").image)
        self.assertEqual(Category.objects.get(slug="wireless-earbuds-headphones").image.name, own)
        self.gadget("Mini Drone", "drones-rc-gadgets")
        menu.clear()
        drones = next(c for c in menu.category_menu()["for_you"] if c["name"] == "Drones")
        self.assertTrue(drones["image"])
