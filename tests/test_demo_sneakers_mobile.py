"""The 20 demo sneaker listings, an All Products offer over every listing, the colour photo in the bag and the
phone layout rules. Run with: python manage.py test tests.test_demo_sneakers_mobile"""
import re
import shutil
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from apps.cart.models import Cart, CartItem
from apps.catalog.management.commands import demo_sneakers
from apps.catalog.management.commands.demo_sneakers import LISTINGS, PHOTO_DIR, PHOTOS, PREFIX, STOCK_ALT
from apps.catalog.models import EU_SIZES, Product
from apps.marketing import services
from apps.marketing.models import Promotion

from .test_footwear import ShoeCase

MEDIA = tempfile.mkdtemp(prefix="ratly-demo-")


@override_settings(MEDIA_ROOT=MEDIA)
class DemoListingTests(ShoeCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        call_command("demo_sneakers", stdout=StringIO())
        self.demo = Product.objects.filter(sku__startswith=PREFIX).order_by("sku")

    def test_twenty_distinct_published_listings_with_labelled_samples(self):
        self.assertEqual(self.demo.count(), 20)
        self.assertEqual(len(set(self.demo.values_list("name", flat=True))), 20)
        self.assertEqual(list(self.demo.values_list("sku", flat=True)), [f"{PREFIX}{n:02d}" for n in range(1, 21)])
        for product in self.demo:
            self.assertEqual(product.status, Product.Status.ACTIVE)
            self.assertTrue(product.category.slug.startswith("sneakers-"), product.category.slug)
            self.assertTrue(product.description.startswith("Demo listing"))
            label = STOCK_ALT if int(product.sku[-2:]) in PHOTOS else "Demo photo:"
            self.assertTrue(all(i.alt_text.startswith(label) for i in product.images.all()), product.sku)

    def test_colour_and_size_variants_within_eu_37_to_44_with_their_own_photo(self):
        for product, listing in zip(self.demo, LISTINGS):
            variants = list(product.variants.select_related("size", "color", "image"))
            self.assertEqual(len(variants), 8 * len(listing[3]))
            self.assertEqual({v.size.name for v in variants}, set(EU_SIZES))
            self.assertEqual({v.color.name for v in variants}, set(listing[3]))
            for v in variants:
                self.assertIn(v.color.name, v.image.alt_text)
            self.assertTrue(any(v.stock for v in variants), product.name)

    def test_running_again_adds_nothing(self):
        call_command("demo_sneakers", stdout=StringIO())
        self.assertEqual(Product.objects.filter(sku__startswith=PREFIX).count(), 20)

    def test_every_listing_is_reachable_through_the_sneakers_catalogue(self):
        found, page = set(), 1
        while True:
            r = self.client.get("/shop/sneakers/", {"page": page})
            if r.status_code != 200:
                break
            slugs = set(re.findall(r'class="pcard__name"><a href="/product/([^/]+)/"', r.content.decode()))
            if not slugs or slugs <= found:
                break
            found |= slugs
            page += 1
        self.assertEqual(set(self.demo.values_list("slug", flat=True)) - found, set())

    def test_an_all_products_offer_reaches_every_published_product(self):
        now = timezone.now()
        sale = Promotion.objects.create(name="Trial: All products 10% off", scope="all", kind="percent", value=10,
                                        starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(days=30))
        services.start(sale)
        live = Product.objects.filter(status=Product.Status.ACTIVE)
        self.assertEqual(live.filter(discount_price__isnull=False).count(), live.count())
        gum = Product.objects.get(sku=f"{PREFIX}01")
        self.assertEqual(gum.discount_price, 3285)
        page = self.client.get(gum.get_absolute_url()).content.decode()
        self.assertIn("pdp-price is-sale", page)
        self.assertIn("10% Off", self.client.get("/shop/sneakers/").content.decode())

    def test_the_bag_shows_the_photo_of_the_chosen_colour(self):
        user = get_user_model().objects.create_user(email="shoe@example.com", password="pw-12345-long")
        self.client.force_login(user)
        product = self.demo.first()
        second = product.variants.filter(color__name=LISTINGS[0][3][1]).first()
        CartItem.objects.create(cart=Cart.objects.get_or_create(user=user)[0], variant=second, quantity=1)
        page = self.client.get("/cart/").content.decode()
        self.assertIn(Path(second.image.image.name).stem, page)

    def test_remove_takes_the_listings_and_their_files_out(self):
        files = [Path(settings.MEDIA_ROOT, i.image.name) for p in self.demo for i in p.images.all()]
        self.assertTrue(all(f.exists() for f in files))
        with self.captureOnCommitCallbacks(execute=True):
            call_command("demo_sneakers", "--remove", stdout=StringIO())
        self.assertFalse(Product.objects.filter(sku__startswith=PREFIX).exists())
        self.assertFalse(any(f.exists() for f in files))


@override_settings(MEDIA_ROOT=MEDIA)
class DemoPhotoTests(ShoeCase):
    """--photos: listings made before the stock photos get them, and are renamed and recoloured to match."""
    OLD = {3: ("Clean Court Leather", "sneakers-classic-court-leather", 3950, ["White", "Black"], "leather", "low",
               "lace", True),
           15: ("Hoop High Leather", "sneakers-basketball", 4850, ["White", "Scarlet"], "leather", "high", "lace",
                False),
           2: ("Retro Terrace Trainer", "sneakers-retro-court-gum-sole", 3450, ["Green", "Burgundy"], "suede", "low",
               "lace", False)}

    def setUp(self):
        super().setUp()
        old = list(LISTINGS)
        for number, listing in self.OLD.items():
            old[number - 1] = listing
        with mock.patch.object(demo_sneakers, "LISTINGS", old), mock.patch.object(demo_sneakers, "PHOTOS", {}):
            call_command("demo_sneakers", stdout=StringIO())
        self.court = Product.objects.get(sku=f"{PREFIX}03")
        self.drawn = [Path(settings.MEDIA_ROOT, i.image.name) for i in self.court.images.all()]

    def refit(self):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command("demo_sneakers", "--photos", stdout=out)
        return out.getvalue()

    def test_every_photo_file_is_there_and_credited(self):
        credits = (PHOTO_DIR / "CREDITS.md").read_text(encoding="utf-8")
        for photos in PHOTOS.values():
            for colour, filename, view, shows in photos:
                self.assertTrue((PHOTO_DIR / filename).is_file(), filename)
                self.assertIn(f"| {filename} |", credits)
                self.assertIn(colour.lower(), filename)

    def test_a_one_colour_photo_renames_the_listing_and_drops_the_other_colour(self):
        self.assertEqual(self.court.variants.count(), 16)
        self.refit()
        court = Product.objects.get(sku=f"{PREFIX}03")
        self.assertEqual((court.name, court.slug), ("Red Leather Court Low", "red-leather-court-low"))
        variants = list(court.variants.select_related("color", "image", "size"))
        self.assertEqual(len(variants), 8)
        self.assertEqual({v.color.name for v in variants}, {"Scarlet"})
        self.assertEqual({v.size.name for v in variants}, set(EU_SIZES))
        self.assertTrue(all(v.image.alt_text.startswith(f"{STOCK_ALT}: Red Leather Court Low in Scarlet")
                            for v in variants))
        self.assertEqual(court.images.count(), 1)
        self.assertEqual(court.primary_image.view, "main")
        self.assertFalse(any(f.exists() for f in self.drawn))  # the drawn pictures went with them
        from apps.catalog.models import Category
        self.assertIn("demo-snk-03-scarlet-1", Category.objects.get(slug="sneakers").image.name)

    def test_two_colours_keep_their_sizes_and_each_shows_its_own_photos(self):
        self.refit()
        hoop = Product.objects.get(sku=f"{PREFIX}15")
        self.assertEqual(hoop.name, "Light-Up High Top")
        self.assertEqual(hoop.images.count(), 6)
        for colour in ("Black", "Scarlet"):
            variants = hoop.variants.filter(color__name=colour)
            self.assertEqual(variants.count(), 8)
            self.assertTrue(all(f" in {colour}," in v.image.alt_text for v in variants))
        self.assertEqual(hoop.images.filter(view="closeup").count(), 1)

    def test_a_listing_in_a_customers_bag_is_left_alone_and_running_again_changes_nothing(self):
        user = get_user_model().objects.create_user(email="bag@example.com", password="pw-12345-long")
        retro = Product.objects.get(sku=f"{PREFIX}02")
        CartItem.objects.create(cart=Cart.objects.get_or_create(user=user)[0], variant=retro.variants.first(),
                                quantity=1)
        out = self.refit()
        self.assertIn(f"{PREFIX}02 (is in a customer's bag)", out)
        retro.refresh_from_db()
        self.assertEqual(retro.name, "Retro Terrace Trainer")
        self.assertEqual(retro.variants.count(), 16)
        self.assertIn(f"{PREFIX}03 (already has its photos)", self.refit())
        self.assertEqual(Product.objects.get(sku=f"{PREFIX}03").images.count(), 1)


class PhoneLayoutTests(SimpleTestCase):
    css = Path(settings.BASE_DIR, "static/css/store.css").read_text(encoding="utf-8")

    def test_narrow_cards_stack_their_two_buttons_on_one_line_each(self):
        block = re.search(r"@container \(max-width: 230px\) \{(.*?)\n\}", self.css, re.S).group(1)
        self.assertIn(".pcard__buy { grid-template-columns: 1fr;", block)
        self.assertIn("white-space: nowrap", block)

    def test_the_footer_keeps_clear_of_the_bottom_bar_and_the_home_indicator(self):
        self.assertIn(".mk .mk-footer { padding-bottom: calc(84px + env(safe-area-inset-bottom)); }", self.css)
