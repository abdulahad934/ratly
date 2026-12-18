"""Clothes rail: homepage campaigns of real products hanging on a rail, managed from the admin panel.
Run with: python manage.py test"""
import io
from datetime import timedelta

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.catalog.models import Product
from apps.core import home_sections
from apps.core.models import ProductRail, RailItem
from apps.core.site import clear as clear_site_cache, load_settings
from apps.dashboard.models import AuditLog

from .layout import switch_on
from .test_admin_panel import LedgerTestCase


def cutout():
    buf = io.BytesIO()
    Image.new("RGBA", (60, 80), (20, 30, 60, 0)).save(buf, "PNG")
    return SimpleUploadedFile("hoodie.png", buf.getvalue(), "image/png")


class RailTestCase(LedgerTestCase):
    def setUp(self):
        super().setUp()
        settings = load_settings()
        settings.home_sections = home_sections.default()
        settings.save()
        clear_site_cache()
        self.rail = ProductRail.objects.create(name="New Arrivals", title="Fresh off the rail")
        self.item = RailItem.objects.create(rail=self.rail, product=self.product, note="Heavy fleece in undyed bone.")

    def form_data(self, pieces, **changes):
        data = {"name": "Men", "title": "Men's collection", "button_text": "Shop men", "link": "/shop/men/",
                "wall": "stone", "is_active": "on", "order": "1", "eyebrow": "", "subtitle": "",
                "pieces-TOTAL_FORMS": str(len(pieces)), "pieces-INITIAL_FORMS": "0",
                "pieces-MIN_NUM_FORMS": "0", "pieces-MAX_NUM_FORMS": "40", **changes}
        for n, piece in enumerate(pieces):
            for key, value in piece.items():
                data[f"pieces-{n}-{key}"] = value
        return data


class ShopRailTests(RailTestCase):
    def setUp(self):
        super().setUp()
        switch_on("rail")

    def test_live_rail_hangs_real_products_on_the_homepage(self):
        page = self.client.get("/")
        self.assertContains(page, "Fresh off the rail")
        self.assertContains(page, 'data-cr-piece data-id="%d"' % self.item.pk)
        self.assertContains(page, "Silk Dress")
        self.assertContains(page, "js/rail.js")

    def test_switched_off_scheduled_or_ended_rails_stay_hidden(self):
        now = timezone.now()
        for changes in ({"is_active": False}, {"starts_at": now + timedelta(days=1)}, {"ends_at": now - timedelta(minutes=1)}):
            ProductRail.objects.filter(pk=self.rail.pk).update(**{"is_active": True, "starts_at": None, "ends_at": None, **changes})
            self.assertNotContains(self.client.get("/"), "Fresh off the rail", msg_prefix=str(changes))

    def test_products_not_on_sale_never_hang(self):
        Product.objects.filter(pk=self.product.pk).update(status=Product.Status.DRAFT)
        self.assertNotContains(self.client.get("/"), "data-cr-piece")

    def test_several_rails_become_tabs(self):
        other = ProductRail.objects.create(name="Women", title="For her", order=1)
        RailItem.objects.create(rail=other, product=self.product)
        page = self.client.get("/")
        self.assertContains(page, 'role="tablist"')
        self.assertContains(page, "For her")

    def test_section_can_be_switched_off_from_the_homepage_settings(self):
        settings = load_settings()
        settings.home_sections = [{"key": k, "on": k != "rail"} for k in home_sections.KEYS]
        settings.save()
        clear_site_cache()
        self.assertNotContains(self.client.get("/"), "data-cr-piece")

    def test_opened_piece_shows_sizes_in_stock_and_adds_to_the_bag(self):
        page = self.client.get(reverse("core:rail_piece", args=[self.item.pk]))
        self.assertContains(page, "Heavy fleece in undyed bone.")
        self.assertContains(page, "01 / 01")
        self.assertContains(page, f"&quot;id&quot;:{self.variant.pk}")
        self.assertContains(page, 'action="%s"' % reverse("cart:add"))
        self.add()
        self.assertEqual(self.client.get(reverse("cart:detail")).status_code, 200)

    def test_hidden_rails_are_not_reachable_but_staff_can_preview_them(self):
        ProductRail.objects.filter(pk=self.rail.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse("core:rail_piece", args=[self.item.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("core:rail_preview", args=[self.rail.pk])).status_code, 404)
        self.client.force_login(self.admin)
        preview = self.client.get(reverse("core:rail_preview", args=[self.rail.pk]))
        self.assertContains(preview, "Fresh off the rail")
        self.assertContains(preview, "noindex")
        self.assertEqual(self.client.get(reverse("core:rail_piece", args=[self.item.pk])).status_code, 200)


class AdminRailTests(RailTestCase):
    def test_super_admin_creates_a_rail_with_pieces_and_a_cutout(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("dashboard:rail_new"), self.form_data(
            [{"product": self.product.pk, "order": "0", "note": "Boxy fit", "cutout": cutout()}]))
        rail = ProductRail.objects.get(name="Men")
        self.assertRedirects(response, reverse("dashboard:rail_edit", args=[rail.pk]))
        piece = rail.items.get()
        self.assertTrue(piece.cutout.name.endswith(".webp"))
        with piece.cutout.open() as f:
            self.assertEqual(Image.open(f).mode, "RGBA")  # the transparent background is kept
        self.assertTrue(AuditLog.objects.filter(action="rail_add").exists())

    def test_a_product_hangs_only_once_per_rail(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("dashboard:rail_new"), self.form_data(
            [{"product": self.product.pk, "order": "0"}, {"product": self.product.pk, "order": "1"}]))
        self.assertContains(response, "Each product can hang on a rail only once.")
        self.assertFalse(ProductRail.objects.filter(name="Men").exists())

    def test_schedule_end_must_follow_start(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("dashboard:rail_new"), self.form_data(
            [], starts_at="2026-12-20T10:00", ends_at="2026-12-19T10:00"))
        self.assertContains(response, "The end must be after the start.")

    def test_switch_reorder_and_delete_keep_products(self):
        second = ProductRail.objects.create(name="Women", title="For her", order=1)
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:rail_action", args=[second.pk]), {"action": "up"})
        self.assertEqual(list(ProductRail.objects.values_list("name", flat=True)), ["Women", "New Arrivals"])
        self.client.post(reverse("dashboard:rail_action", args=[self.rail.pk]), {"action": "toggle"})
        self.rail.refresh_from_db()
        self.assertFalse(self.rail.is_active)
        self.client.post(reverse("dashboard:rail_delete", args=[self.rail.pk]))
        self.assertFalse(ProductRail.objects.filter(pk=self.rail.pk).exists())
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())

    def test_pages_open_and_the_menu_links_them(self):
        self.client.force_login(self.admin)
        listing = self.client.get(reverse("dashboard:rails"))
        self.assertContains(listing, "New Arrivals")
        self.assertContains(listing, "Live")
        self.assertContains(listing, reverse("dashboard:rails"))
        self.assertEqual(self.client.get(reverse("dashboard:rail_edit", args=[self.rail.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboard:rail_new")).status_code, 200)

    def test_staff_without_content_rights_are_kept_out(self):
        manager = self.member("Order Manager")
        manager.groups.set([Group.objects.get(name="Order Manager")])
        self.client.force_login(manager)
        self.assertEqual(self.client.get(reverse("dashboard:rails")).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:rail_new"), self.form_data([])).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:rail_action", args=[self.rail.pk]),
                                          {"action": "toggle"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:rail_delete", args=[self.rail.pk])).status_code, 403)
        self.assertTrue(ProductRail.objects.filter(pk=self.rail.pk, is_active=True).exists())
