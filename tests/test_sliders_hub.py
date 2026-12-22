"""Content Management > Banners & Sliders: the hub, the Shop Collections tiles, the New Arrivals and Offers rows, the
offer popup order, the hero crop preview, the staff preview of the homepage and the storefront look of the admin.
Run with: python manage.py test tests.test_sliders_hub"""
import io
import re
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.catalog.models import Product, ProductImage
from apps.core.models import Banner, ProductRow, Showcase, ShowcasePhoto
from apps.dashboard.models import AuditLog
from apps.marketing import popup, services
from apps.marketing.models import Promotion

from .test_footwear import ShoeCase

MEDIA = tempfile.mkdtemp(prefix="ratly-sliders-")


def picture(name="p.png", colour=(200, 30, 30), size=(40, 40)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), "image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class SlidersCase(ShoeCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.boot = self.shoe("Chelsea Boot", "men-open-toe-sandals", 5200, {(42, "Black"): 2})
        Product.objects.update(status=Product.Status.ACTIVE)
        for p in (self.sandal, self.pump, self.boot):
            ProductImage.objects.create(product=p, image=picture(f"{p.sku}.png"))
        self.User = get_user_model()

    def staff(self, *perms, email="editor@example.com"):
        user = self.User.objects.create_user(email=email, password="pw-12345-long", is_staff=True)
        for perm in perms:
            app, code = perm.split(".")
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=code))
        self.client.force_login(user)
        return user

    def boss(self):
        self.client.force_login(self.User.objects.create_superuser("boss@example.com", "x"))

    def home(self, **params):
        return self.client.get("/", params).content.decode()


class HubTests(SlidersCase):
    def test_the_hub_lists_every_storefront_carousel_with_status_and_order(self):
        self.boss()
        page = self.client.get(reverse("dashboard:sliders"))
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        names = ["Homepage Hero", "Special Offer Popup", "Shop Collections", "New Arrivals", "Offers",
                 "Product Galleries", "Announcement Bar", "Product Rails"]
        positions = [html.index(f"<h2>{n}</h2>") for n in names]
        self.assertEqual(positions, sorted(positions))  # the order shoppers meet them
        for link in (reverse("dashboard:crud", args=["banners"]), reverse("dashboard:slider_popup"),
                     reverse("dashboard:showcases"), reverse("dashboard:product_row", args=["shop_new"]),
                     reverse("dashboard:product_row", args=["shop_deals"]), reverse("dashboard:products"),
                     reverse("dashboard:settings"), reverse("dashboard:rails")):
            self.assertIn(link, html)
        self.assertIn("pill pill--", html)
        self.assertIn("on page", html)  # display order of the homepage sections
        self.assertIn('src="/?preview=1&amp;popup=0"', html)  # desktop and phone preview frames
        self.assertIn("Phone, 390 px", html)

    def test_the_hub_is_in_content_management_in_the_sidebar(self):
        self.boss()
        html = self.client.get(reverse("dashboard:overview")).content.decode()
        self.assertIn("Content Management", html)
        self.assertIn(reverse("dashboard:sliders"), html)

    def test_customers_and_staff_without_banner_rights_are_kept_out(self):
        self.client.force_login(self.User.objects.create_user(email="shopper@example.com", password="pw-12345-long"))
        self.assertNotEqual(self.client.get(reverse("dashboard:sliders")).status_code, 200)
        self.staff("catalog.view_product", email="clerk@example.com")
        self.assertEqual(self.client.get(reverse("dashboard:sliders")).status_code, 403)


class PreviewTests(SlidersCase):
    def setUp(self):
        super().setUp()
        self.live = Banner.objects.create(title="Live Campaign", image=picture("live.png"), link="/shop/men/", order=1)
        self.hidden = Banner.objects.create(title="Hidden Campaign", image=picture("hid.png"), is_active=False, order=2)
        self.later = Banner.objects.create(title="Later Campaign", image=picture("later.png"), order=3,
                                           starts_at=timezone.now() + timedelta(days=2))

    def test_shoppers_see_only_live_slides(self):
        html = self.home()
        self.assertIn("Live Campaign", html)
        self.assertNotIn("Hidden Campaign", html)
        self.assertNotIn("Later Campaign", html)
        self.assertNotIn("Hidden Campaign", self.home(preview=1))  # ?preview=1 means nothing to shoppers

    def test_staff_preview_shows_hidden_and_scheduled_slides_marked_and_may_be_framed(self):
        self.staff("core.view_banner")
        response = self.client.get("/", {"preview": "1"})
        html = response.content.decode()
        self.assertIn("Hidden Campaign", html)
        self.assertIn("Preview only: Hidden", html)
        self.assertIn("Later Campaign", html)
        self.assertIn("Preview only: Starts", html)
        self.assertIn("Staff preview", html)
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("no-cache", response["Cache-Control"])
        self.assertIn("frame-ancestors 'self'", response["Content-Security-Policy"])
        normal = self.client.get("/")  # the normal homepage cannot be framed
        self.assertEqual(normal["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", normal["Content-Security-Policy"])

    def test_staff_edit_reorder_publish_and_disable_a_hero_slide(self):
        self.boss()
        edit = reverse("dashboard:crud_edit", args=["banners", self.hidden.pk])
        page = self.client.get(edit).content.decode()
        self.assertIn("Crop preview", page)
        self.assertIn("js/banner-crop.js", page)
        data = {"placement": "hero", "title": "Hidden Campaign v2", "subtitle": "", "button_text": "Shop the edit",
                "link": "/shop/women/", "text_tone": "dark", "tab_label": "", "eyebrow": "", "order": "0",
                "is_active": "on", "starts_at": "", "ends_at": ""}
        self.client.post(edit, data)
        self.hidden.refresh_from_db()
        self.assertTrue(self.hidden.is_active)  # published
        html = self.home()
        self.assertIn("Hidden Campaign v2", html)
        self.assertIn("Shop the edit", html)
        self.assertLess(html.index("Hidden Campaign v2"), html.index("Live Campaign"))  # order 0 comes first
        self.client.post(edit, {**data, "is_active": ""})  # disabled again
        self.assertNotIn("Hidden Campaign v2", self.home())


class OfferPopupOrderTests(SlidersCase):
    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.sale = Promotion.objects.create(name="Weekend 20% off", scope="all", kind="percent", value=20,
                                             starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(days=3))
        self.second = Promotion.objects.create(name="Boot week", scope="all", kind="percent", value=10,
                                               starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(days=1))
        services.start(self.sale)

    def test_staff_order_the_popup_products_and_the_price_comes_from_the_sale(self):
        self.boss()
        url = reverse("dashboard:slider_popup_sale", args=[self.sale.pk])
        self.assertContains(self.client.get(url), "Chelsea Boot")
        self.client.post(url, {"in_popup": "on", "pick": [self.sandal.pk, self.boot.pk, self.pump.pk],
                               f"pos_{self.sandal.pk}": "3", f"pos_{self.boot.pk}": "1", f"pos_{self.pump.pk}": "2"})
        self.sale.refresh_from_db()
        self.assertTrue(self.sale.in_popup)
        self.assertEqual(self.sale.popup_sequence, [self.boot.pk, self.pump.pk, self.sandal.pk])
        slides = popup.slides()
        self.assertEqual([s["product"].name for s in slides], ["Chelsea Boot", "Plain Pump", "Two-Strap Sandal"])
        self.boot.refresh_from_db()
        self.assertEqual(slides[0]["price"], self.boot.discount_price)  # the sale's own price
        self.assertEqual(slides[0]["save"], self.boot.price - self.boot.discount_price)
        self.assertEqual(self.sale.status, Promotion.Status.RUNNING)  # saving the popup never touched the sale
        self.assertTrue(AuditLog.objects.filter(action="promotion_popup").exists())
        html = self.home()
        self.assertIn('id="offer-popup"', html)
        self.assertIn(f"Save ৳{self.boot.price - self.boot.discount_price:,.0f}", html)
        self.assertLess(html.index("Chelsea Boot", html.index('id="offer-popup"')),
                        html.index("Plain Pump", html.index('id="offer-popup"')))

    def test_sales_in_the_popup_are_ordered_by_staff(self):
        runner = self.shoe("Court Runner", "women-pumps", 4100, {(38, "Black"): 2})
        Product.objects.filter(pk=runner.pk).update(status=Product.Status.ACTIVE)
        ProductImage.objects.create(product=runner, image=picture("runner.png"))
        Promotion.objects.filter(pk=self.second.pk).update(scope="chosen")
        self.second.refresh_from_db()
        self.second.products.set([runner])
        services.start(self.second)
        self.boot = runner
        Promotion.objects.filter(pk__in=[self.sale.pk, self.second.pk]).update(in_popup=True)
        Promotion.objects.filter(pk=self.sale.pk).update(popup_sequence=[self.sandal.pk])
        self.sale.popup_products.set([self.sandal])
        self.second.popup_products.set([self.boot])
        first = lambda: popup.slides()[0]["promotion"].pk
        self.assertEqual(first(), self.second.pk)  # ends sooner, so first by default
        self.boss()
        self.client.post(reverse("dashboard:slider_popup_move", args=[self.sale.pk]), {"action": "up"})
        self.assertEqual(first(), self.sale.pk)
        page = self.client.get(reverse("dashboard:slider_popup")).content.decode()
        self.assertIn("Shown now", page)

    def test_more_than_six_products_or_foreign_products_are_refused(self):
        self.boss()
        extra = [self.shoe(f"Runner {n}", "women-pumps", 2000 + n, {(38, "Black"): 1}).pk for n in range(6)]
        Product.objects.update(status=Product.Status.ACTIVE)
        Promotion.objects.filter(pk=self.second.pk).update(scope="chosen")
        self.second.refresh_from_db()
        self.second.products.set(extra)
        services.start(self.second)
        url = reverse("dashboard:slider_popup_sale", args=[self.second.pk])
        self.client.post(url, {"in_popup": "on", "pick": [self.sandal.pk, extra[0]]})  # the sandal is not in this sale
        self.assertEqual(Promotion.objects.get(pk=self.second.pk).popup_sequence, [extra[0]])
        extra.append(self.shoe("Runner 7", "women-pumps", 2999, {(38, "Black"): 1}).pk)
        Product.objects.update(status=Product.Status.ACTIVE)
        Promotion.objects.filter(pk=self.second.pk).update(scope="all")  # a scheduled sale offers every product
        Promotion.objects.filter(pk=self.second.pk).update(status=Promotion.Status.SCHEDULED)
        page = self.client.post(url, {"in_popup": "on", "pick": extra})
        self.assertContains(page, "Choose up to 6 products.")

    def test_staff_without_promotion_rights_cannot_change_the_popup(self):
        self.staff("core.view_banner", "marketing.view_promotion")
        self.assertEqual(self.client.post(reverse("dashboard:slider_popup_sale", args=[self.sale.pk]),
                                          {"in_popup": "on"}).status_code, 403)
        self.sale.refresh_from_db()
        self.assertFalse(self.sale.in_popup)


class CollectionTileTests(SlidersCase):
    def form(self, tile, photos=(), **changes):
        data = {"title": tile.title, "subtitle": tile.subtitle, "button_text": "", "link": "", "interval": "5",
                "order": str(tile.order), "is_active": "on" if tile.is_active else "", "dark": "on" if tile.dark else "",
                "photos-TOTAL_FORMS": str(len(photos)), "photos-INITIAL_FORMS": "0", "photos-MIN_NUM_FORMS": "0",
                "photos-MAX_NUM_FORMS": "12", **changes}
        for n, photo in enumerate(photos):
            for key, value in photo.items():
                data[f"photos-{n}-{key}"] = value
        return data

    def test_the_tiles_start_with_the_texts_the_homepage_had(self):
        self.assertEqual(list(Showcase.objects.values_list("key", flat=True)), ["sneakers", "men", "women"])
        html = self.home()
        self.assertIn("Men’s Collection", html)
        self.assertIn("Heels, flats and sandals", html)
        self.assertIn('data-loop-every="5000"', html)

    def test_staff_edit_a_tile_its_photos_order_and_pace(self):
        self.boss()
        men = Showcase.objects.get(key="men")
        url = reverse("dashboard:showcase", args=[men.pk])
        self.assertContains(self.client.get(url), "Photos")
        self.client.post(url, self.form(men, [{"image": picture("b.png", (0, 0, 200)), "alt": "Blue", "order": "2",
                                               "is_active": "on"},
                                              {"image": picture("a.png", (0, 200, 0)), "alt": "Green", "order": "1",
                                               "is_active": "on"}],
                                        title="Gents", subtitle="Boots and brogues", button_text="See gents",
                                        link="/shop/men/?style=formal", interval="7"))
        men.refresh_from_db()
        self.assertEqual((men.title, men.interval), ("Gents", 7))
        self.assertEqual([p.alt for p in men.photos.all()], ["Green", "Blue"])
        html = self.home()
        tile = html[html.index("Gents") - 1500:html.index("See gents") + 1200]
        self.assertIn('href="/shop/men/?style=formal"', tile)
        self.assertIn('data-loop-every="7000"', tile)
        self.assertIn("showcases/", tile)
        self.assertLess(tile.index(men.photos.all()[0].image.name.split("/")[-1].rsplit(".", 1)[0]),
                        tile.index(men.photos.all()[1].image.name.split("/")[-1].rsplit(".", 1)[0]))

    def test_hidden_photos_and_tiles_show_only_in_the_staff_preview(self):
        men = Showcase.objects.get(key="men")
        ShowcasePhoto.objects.create(showcase=men, image=picture("own.png"), is_active=False)
        self.assertNotIn("showcases/", self.home())  # a hidden photo: the automatic product photos instead
        self.boss()
        self.client.post(reverse("dashboard:showcase_action", args=[men.pk]), {"action": "toggle"})
        men.refresh_from_db()
        self.assertFalse(men.is_active)
        self.client.logout()
        self.assertNotIn("Men’s Collection", self.home())
        self.boss_again = self.staff("core.view_banner", email="viewer@example.com")
        preview = self.home(preview=1)
        self.assertIn("Men’s Collection", preview)
        self.assertIn("Hidden from shoppers", preview)
        self.assertIn("showcases/", preview)

    def test_tiles_are_reordered_and_rotate_independently(self):
        self.boss()
        women = Showcase.objects.get(key="women")
        Showcase.objects.filter(key="men").update(interval=9)
        self.client.post(reverse("dashboard:showcase_action", args=[women.pk]), {"action": "up"})
        html = self.home()
        self.assertLess(html.index("Women’s Collection"), html.index("Men’s Collection"))
        self.assertIn('data-loop-every="9000"', html)
        self.assertIn('data-loop-every="5000"', html)

    def test_viewers_cannot_change_a_tile(self):
        self.staff("core.view_banner")
        men = Showcase.objects.get(key="men")
        self.assertEqual(self.client.post(reverse("dashboard:showcase", args=[men.pk]),
                                          self.form(men, title="Nope")).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:showcase_action", args=[men.pk]),
                                          {"action": "toggle"}).status_code, 403)
        men.refresh_from_db()
        self.assertEqual((men.title, men.is_active), ("Men’s Collection", True))


class ProductRowTests(SlidersCase):
    def setUp(self):
        super().setUp()
        Product.objects.update(is_new_arrival=True)
        Product.objects.filter(pk=self.pump.pk).update(is_new_arrival=False)  # not eligible for New Arrivals

    def row_html(self, key):
        html = self.home()
        start = html.index(f'id="{key}"')
        return html[start - 200:html.index("shelf__bar", start)]

    def test_automatic_rows_keep_the_catalogue_rules(self):
        row = self.row_html("shop_new")
        self.assertIn("Chelsea Boot", row)
        self.assertNotIn("Plain Pump", row)
        self.assertIn('data-row-autoplay="5000"', row)

    def test_staff_choose_order_and_pace_of_a_row(self):
        self.boss()
        url = reverse("dashboard:product_row", args=["shop_new"])
        page = self.client.get(url).content.decode()
        self.assertIn("Chelsea Boot", page)
        self.assertNotIn("Plain Pump", page)  # only eligible products are offered
        self.client.post(url, {"mode": "chosen", "autoplay": "on", "interval": "8",
                               "pick": [self.sandal.pk, self.boot.pk, self.pump.pk],
                               f"pos_{self.sandal.pk}": "2", f"pos_{self.boot.pk}": "1", f"pos_{self.pump.pk}": "3"})
        row = ProductRow.objects.get(key="shop_new")
        self.assertEqual((row.mode, row.interval), ("chosen", 8))
        self.assertEqual([i.product_id for i in row.items.all()], [self.boot.pk, self.sandal.pk])  # the pump is ignored
        html = self.row_html("shop_new")
        self.assertIn('data-row-autoplay="8000"', html)
        self.assertLess(html.index("Chelsea Boot"), html.index("Two-Strap Sandal"))
        Product.objects.filter(pk=self.boot.pk).update(is_new_arrival=False)  # stops being eligible: drops out
        self.assertNotIn("Chelsea Boot", self.row_html("shop_new"))

    def test_a_row_can_stand_still(self):
        self.boss()
        self.client.post(reverse("dashboard:product_row", args=["shop_new"]), {"mode": "auto", "interval": "5"})
        self.assertNotIn("data-row-autoplay", self.row_html("shop_new"))

    def test_the_interval_stays_between_2_and_30_seconds(self):
        self.boss()
        page = self.client.post(reverse("dashboard:product_row", args=["shop_new"]),
                                {"mode": "auto", "autoplay": "on", "interval": "1"})
        self.assertContains(page, "Use a number of seconds from 2 to 30.")
        self.assertEqual(ProductRow.objects.get(key="shop_new").interval, 5)

    def test_offers_row_chooses_only_real_offers(self):
        now = timezone.now()
        sale = Promotion.objects.create(name="Half", scope="chosen", kind="percent", value=50,
                                        starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(days=1))
        sale.products.set([self.boot])
        services.start(sale)
        self.boss()
        url = reverse("dashboard:product_row", args=["shop_deals"])
        page = self.client.get(url).content.decode()
        self.assertIn("Chelsea Boot", page)
        self.assertNotIn("Two-Strap Sandal", page)
        self.client.post(url, {"mode": "chosen", "autoplay": "on", "interval": "6", "pick": [self.boot.pk]})
        self.assertIn('data-row-autoplay="6000"', self.row_html("shop_deals"))


class AdminLookTests(SimpleTestCase):
    css = Path(settings.BASE_DIR, "static/css/dashboard.css").read_text(encoding="utf-8")

    def test_light_storefront_palette_is_the_default(self):
        theme = Path(settings.BASE_DIR, "static/js/dash-theme.js").read_text(encoding="utf-8")
        self.assertIn('theme === "dark" ? "dark" : "light"', theme)
        base = Path(settings.BASE_DIR, "templates/dashboard/base.html").read_text(encoding="utf-8")
        self.assertIn('data-theme="light"', base)
        root = self.css[self.css.index(":root {"):self.css.index("}", self.css.index(":root {"))]
        for token in ("--bg: #f7f7f2", "--side: #161a17", "--btn: #c8ef72", "--on-btn: #161a17", "--text: #161a17"):
            self.assertIn(token, root)

    def test_lime_fills_never_carry_white_text(self):
        for rule in re.findall(r"[^{}]*\{[^}]*background: var\(--btn\)[^}]*\}", self.css):
            self.assertNotIn("color: #fff", rule, rule)

    def test_page_titles_use_the_campaign_serif(self):
        self.assertIn('font-family: "Campaign Serif"', self.css)
        self.assertIn(".head h1 { font-family: var(--serif)", self.css)

    def test_slider_scripts_read_the_staff_pace(self):
        js = Path(settings.BASE_DIR, "static/js/market.js").read_text(encoding="utf-8")
        self.assertIn("pace(box.dataset.loopEvery)", js)
        self.assertIn("pace(section.dataset.rowAutoplay)", js)
