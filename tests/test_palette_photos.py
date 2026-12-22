"""Replacing a product's whole photo gallery (old files deleted only when unused) and the RATLY colour palette.
Run with: python manage.py test tests.test_palette_photos"""
import io
import re
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.catalog.media_files import delete_unused, in_use
from apps.catalog.models import Product, ProductImage

from .test_marketplace import MarketTestCase

MEDIA = tempfile.mkdtemp(prefix="ratly-media-")


def picture(name, size=(1200, 1000), colour=(232, 230, 224)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), "image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class GalleryReplacementTests(MarketTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.old = [self.product.images.create(image=picture(f"old{i}.png", (600, 780)), order=i) for i in range(2)]
        self.url = reverse("dashboard:product_photos", args=[self.product.pk])
        self.client.force_login(self.admin)

    def form(self, **extra):
        data = {"photos-TOTAL_FORMS": "0", "photos-INITIAL_FORMS": "0", "photos-MIN_NUM_FORMS": "0",
                "photos-MAX_NUM_FORMS": "1000"}
        data.update(extra)
        return data

    def test_the_whole_gallery_is_replaced_and_unused_files_deleted(self):
        names = [p.image.name for p in self.old]
        default_storage.save(f"cache/400/{names[0]}", ContentFile(b"resized copy"))
        # Another record still uses the second file: it must stay.
        other = Product.objects.create(name="Other", sku="O-1", category=self.women, price=100)
        other.images.create(image=names[1])
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, self.form(replace_all="on", new_images=[
                picture("three-quarter.png", colour=(200, 40, 40)), picture("side.png"), picture("sole.png")]))
        self.assertRedirects(response, self.url)
        photos = list(self.product.images.order_by("order"))
        self.assertEqual(len(photos), 3)
        self.assertEqual((photos[0].order, photos[0].view), (0, ProductImage.View.MAIN))  # the cover
        with photos[0].image.open("rb") as f:  # the first photo chosen is the cover
            red, green, _ = Image.open(f).convert("RGB").getpixel((5, 5))
            self.assertTrue(red > 170 and green < 80, (red, green))  # WebP keeps it close, not exact
        self.assertFalse(ProductImage.objects.filter(pk__in=[p.pk for p in self.old]).exists())
        self.assertFalse(default_storage.exists(names[0]))
        self.assertFalse(default_storage.exists(f"cache/400/{names[0]}"))
        self.assertTrue(default_storage.exists(names[1]))  # still used by the other product
        self.assertTrue(all(default_storage.exists(p.image.name) for p in photos))
        self.assertEqual(self.product.primary_image, photos[0])

    def test_small_photos_or_no_photos_change_nothing(self):
        before = list(self.product.images.values_list("pk", flat=True))
        response = self.client.post(self.url, self.form(replace_all="on", new_images=[picture("big.png"),
                                                                                    picture("tiny.png", (600, 780))]))
        self.assertContains(response, "too small for the new gallery")
        self.assertContains(response, "tiny.png (600 x 780)")
        self.assertContains(self.client.post(self.url, self.form(replace_all="on")),
                            "Choose the new photos to replace the gallery with.")
        self.assertEqual(list(self.product.images.values_list("pk", flat=True)), before)
        self.assertTrue(all(default_storage.exists(p.image.name) for p in self.old))

    def test_removing_or_replacing_one_photo_deletes_its_old_file(self):
        a, b = self.old
        data = self.form(**{"photos-TOTAL_FORMS": "2", "photos-INITIAL_FORMS": "2"})
        for i, p in enumerate(self.old):
            data.update({f"photos-{i}-id": p.pk, f"photos-{i}-order": i, f"photos-{i}-alt_text": "",
                         f"photos-{i}-view": ""})
        data.update({"photos-0-DELETE": "on", "photos-1-image": picture("better.png")})
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, data)
        self.assertRedirects(response, self.url)
        self.assertFalse(default_storage.exists(a.image.name))
        self.assertFalse(default_storage.exists(b.image.name))
        self.assertEqual(self.product.images.count(), 1)
        self.assertTrue(default_storage.exists(self.product.images.get().image.name))

    def test_a_file_in_use_is_never_deleted(self):
        name = self.old[0].image.name
        self.assertTrue(in_use(name))
        self.assertEqual(delete_unused([name]), [])
        self.assertTrue(default_storage.exists(name))

    def test_only_staff_who_may_change_products_can_replace(self):
        self.client.force_login(self.member("Customer Support", "support@example.com"))
        self.client.post(self.url, self.form(replace_all="on", new_images=[picture("x.png")]))
        self.assertEqual(self.product.images.count(), 2)


class PaletteTests(SimpleTestCase):
    css = (Path(settings.BASE_DIR) / "static/css/store.css").read_text(encoding="utf-8")

    def rule(self, selector):
        return re.search(r"(?m)^" + re.escape(selector) + r" \{([^}]*)\}", self.css)[1]  # a rule of its own

    def test_the_palette_is_one_set_of_shared_variables(self):
        for name, value in {"chalk": "#f7f7f2", "white": "#ffffff", "charcoal": "#161a17", "lime": "#c8ef72",
                            "slate": "#5f6760", "line": "#e3e6df", "sale": "#b54708"}.items():
            self.assertIn(f"--rt-{name}: {value};", self.css)
        for older in ("--brand: var(--rt-charcoal)", "--mk-accent: var(--rt-charcoal)", "--st-page: var(--rt-chalk)",
                      "--st-line: var(--rt-line)", "--st-sale: var(--rt-sale)", "--mk-muted: var(--rt-slate)"):
            self.assertIn(older, self.css)

    def test_buy_now_is_lime_add_to_cart_a_charcoal_outline_and_offers_orange(self):
        self.assertIn("background: var(--rt-lime); color: var(--rt-charcoal)", self.rule(".pcard__buy .is-buy"))
        card = self.rule(".pcard__buy button")
        self.assertIn("border: 1px solid var(--mk-accent)", card)  # charcoal
        self.assertIn("background: #fff", card)
        self.assertIn("background: var(--rt-lime); color: var(--rt-charcoal)", self.rule(".pdp-actions__buy"))
        self.assertIn("color: var(--st-sale)", self.rule(".pcard__price.is-sale .pcard__now"))
        self.assertIn("color: var(--rt-sale)", self.rule(".pdp-price.is-sale b"))
        self.assertIn("color: var(--mk-muted)", self.rule(".pcard__off"))
        self.assertIn("background: var(--rt-charcoal)", self.rule(".mk .mk-footer"))
        self.assertIn("object-fit: contain", self.rule(".pcard__photo img"))  # the whole shoe in its frame
