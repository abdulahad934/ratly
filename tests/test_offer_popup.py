"""The homepage Special Offer popup: which offers it shows, the homepage markup, and the Admin setting.
Run with: python manage.py test tests.test_offer_popup"""
import io
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.catalog.models import Product, ProductImage
from apps.marketing import popup, services
from apps.marketing.models import Promotion

from .test_footwear import ShoeCase

MEDIA = tempfile.mkdtemp(prefix="ratly-offer-")


def photo(product):
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 30, 30)).save(buf, "PNG")
    ProductImage.objects.create(product=product, image=SimpleUploadedFile(f"{product.sku}.png", buf.getvalue()))


@override_settings(MEDIA_ROOT=MEDIA)
class OfferPopupTests(ShoeCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        Product.objects.update(status=Product.Status.ACTIVE)
        self.boot = self.shoe("Chelsea Boot", "men-open-toe-sandals", 5200, {(42, "Black"): 2})
        self.gone = self.shoe("Sold Out Loafer", "men-open-toe-sandals", 3000, {(42, "Black"): 0})
        Product.objects.update(status=Product.Status.ACTIVE)
        for p in (self.sandal, self.pump, self.boot, self.gone):
            photo(p)
        now = timezone.now()
        self.sale = Promotion.objects.create(name="Weekend 20% off", scope="all", kind="percent", value=20,
                                             starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(days=3))
        services.start(self.sale)
        self.sale.refresh_from_db()  # running now

    def names(self):
        return [s["product"].name for s in popup.slides()]

    def test_only_sales_ticked_for_the_popup_are_shown(self):
        self.assertEqual(popup.slides(), [])
        self.assertNotIn("offer-popup", self.client.get("/").content.decode())
        self.sale.in_popup = True
        self.sale.save(update_fields=["in_popup"])
        self.assertEqual(len(popup.slides()), 1)  # nothing chosen: one slide, the sale's newest product on offer

    def test_chosen_products_become_slides_with_the_real_sale_price(self):
        self.sale.in_popup = True
        self.sale.save(update_fields=["in_popup"])
        self.sale.popup_products.set([self.sandal, self.boot])
        slides = popup.slides()
        self.assertEqual(sorted(s["product"].name for s in slides), ["Chelsea Boot", "Two-Strap Sandal"])
        for s in slides:
            s["product"].refresh_from_db()
            self.assertEqual(s["price"], s["product"].discount_price)
            self.assertEqual(s["percent"], 20)
            self.assertLess(s["price"], s["was"])
        page = self.client.get("/").content.decode()
        self.assertEqual(page.count("data-offer-slide"), 2)
        self.assertIn("offerpop--many", page)
        self.assertIn("js/offer-popup.js", page)
        for s in slides:
            self.assertIn(f'href="{s["product"].get_absolute_url()}" data-offer-link', page)

    def test_sold_out_unphotographed_hidden_and_ended_offers_are_left_out(self):
        self.sale.in_popup = True
        self.sale.save(update_fields=["in_popup"])
        ProductImage.objects.filter(product=self.pump).delete()
        Product.objects.filter(pk=self.boot.pk).update(status=Product.Status.DRAFT)
        self.sale.popup_products.set([self.sandal, self.pump, self.boot, self.gone])
        self.assertEqual(self.names(), ["Two-Strap Sandal"])
        page = self.client.get("/").content.decode()
        self.assertEqual(page.count("data-offer-slide"), 1)
        self.assertNotIn("offerpop--many", page)  # one offer: a still popup, no arrows or dots
        self.assertNotIn("data-offer-go", page)
        services.stop(self.sale)
        self.assertEqual(popup.slides(), [])
        self.assertNotIn("offer-popup", self.client.get("/").content.decode())

    def test_staff_choose_the_popup_offers_on_a_running_sale(self):
        url = reverse("dashboard:promotion_popup", args=[self.sale.pk])
        self.client.force_login(get_user_model().objects.create_superuser("boss@example.com", "x"))
        page = self.client.get(reverse("dashboard:promotion", args=[self.sale.pk])).content.decode()
        self.assertIn("Homepage offer popup", page)
        self.client.post(url, {"in_popup": "on", "popup_products": [self.sandal.pk, self.boot.pk]})
        self.sale.refresh_from_db()
        self.assertTrue(self.sale.in_popup)
        self.assertEqual(set(self.sale.popup_products.all()), {self.sandal, self.boot})
        self.assertEqual(len(popup.slides()), 2)
        self.client.post(url, {})  # untick: no popup
        self.sale.refresh_from_db()
        self.assertFalse(self.sale.in_popup)
        self.assertEqual(popup.slides(), [])

    def test_customers_cannot_change_the_popup(self):
        user = get_user_model().objects.create_user(email="shopper@example.com", password="pw-12345-long")
        self.client.force_login(user)
        self.client.post(reverse("dashboard:promotion_popup", args=[self.sale.pk]), {"in_popup": "on"})
        self.sale.refresh_from_db()
        self.assertFalse(self.sale.in_popup)


class OfferPopupScriptTests(SimpleTestCase):
    js = Path(settings.BASE_DIR, "static/js/offer-popup.js").read_text(encoding="utf-8")

    def test_it_opens_on_every_load_and_remembers_nothing(self):
        self.assertIn("pop.showModal()", self.js)
        for storage in ("localStorage", "sessionStorage", "document.cookie"):
            self.assertNotIn(storage, self.js)

    def test_five_seconds_with_reduced_motion_respected(self):
        self.assertIn("DELAY = 5000", self.js)
        self.assertIn("prefers-reduced-motion: reduce", self.js)
