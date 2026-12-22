"""Marketplace: MOQ, wholesale tiers, the marketplace homepage and the single-store (no suppliers) rules.
Run with: python manage.py test"""
import io
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.cart.models import CartItem
from apps.catalog.models import Category, PriceTier, Product, ProductVariant, Size
from apps.core import home_sections
from apps.core.site import clear as clear_site_cache, load_settings
from apps.dashboard.models import AuditLog
from apps.orders.models import Order

from .buying import buy
from .layout import switch_on
from .test_admin_panel import LedgerTestCase

PRIVATE = tempfile.mkdtemp()


def photo(name="licence.png"):
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), (200, 200, 190)).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), "image/png")


@override_settings(PRIVATE_DIR=Path(PRIVATE))
class MarketTestCase(LedgerTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(PRIVATE, ignore_errors=True)

    def setUp(self):
        super().setUp()
        settings = load_settings()
        settings.home_sections = home_sections.default()
        settings.save()
        clear_site_cache()
        self.seller = User.objects.create_user("seller@example.com", "x")  # an ordinary customer account

    def wholesale(self, moq=10, tiers=((50, "800"), (100, "700"))):
        self.product.moq = moq
        self.product.save()
        for quantity, price in tiers:
            PriceTier.objects.create(product=self.product, min_quantity=quantity, price=Decimal(price))
        self.set_stock(500)


class ExistingDataTests(MarketTestCase):
    def test_existing_products_stay_retail_with_the_same_price(self):
        self.assertEqual((self.product.moq, self.product.is_wholesale), (1, False))
        self.assertEqual(self.product.unit_price(5), Decimal("1000"))
        self.assertEqual(self.product.max_quantity, Product.RETAIL_MAX)
        self.add(3)
        self.assertEqual(CartItem.objects.get().line_total, Decimal("3000"))

    def test_retail_orders_still_work_and_keep_the_old_limit_of_ten(self):
        self.set_stock(50)
        self.add(25)
        self.assertEqual(CartItem.objects.get().quantity, 10)
        self.checkout(expected_goods="10000")
        self.assertEqual(Order.objects.get().items.get().unit_price, Decimal("1000"))


class WholesaleTests(MarketTestCase):
    def test_below_the_minimum_order_is_refused(self):
        self.wholesale()
        self.add(5)
        self.assertFalse(CartItem.objects.exists())
        self.add(10)
        self.assertEqual(CartItem.objects.get().quantity, 10)

    def test_minimum_counts_all_options_together(self):
        self.wholesale()
        other = ProductVariant.objects.create(product=self.product, size=Size.objects.create(name="L"),
                                              color=self.color)
        other.inventory.quantity = 500
        other.inventory.save()
        self.client.post(reverse("cart:add"), {"variant": other.pk, "quantity": 4})
        self.assertFalse(CartItem.objects.exists())
        self.add(6)
        self.assertFalse(CartItem.objects.exists())
        self.add(10)
        self.client.post(reverse("cart:add"), {"variant": other.pk, "quantity": 4})
        self.assertEqual(CartItem.objects.count(), 2)

    def test_tier_price_is_charged_for_the_total_quantity(self):
        self.wholesale()
        self.add(60)
        item = CartItem.objects.get()
        self.assertEqual((item.quantity, item.line_total), (60, Decimal("48000")))
        self.checkout(expected_goods="48000")
        line = Order.objects.get().items.get()
        self.assertEqual((line.unit_price, line.quantity), (Decimal("800"), 60))

    def test_wholesale_quantity_can_go_above_ten(self):
        self.wholesale()
        self.add(150)
        self.assertEqual(CartItem.objects.get().quantity, 150)
        self.assertEqual(CartItem.objects.get().unit_price, Decimal("700"))

    def test_checkout_is_refused_when_the_bag_falls_below_the_minimum(self):
        self.wholesale()
        self.add(10)
        self.product.moq = 20
        self.product.save()
        response = self.checkout(expected_goods="10000")
        self.assertRedirects(response, reverse("cart:detail"), fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())

    def test_tier_rows_and_price_range(self):
        self.wholesale()
        self.assertEqual(self.product.tier_rows, [("10-49", Decimal("1000")), ("50-99", Decimal("800")),
                                                  ("≥ 100", Decimal("700"))])
        self.assertEqual(self.product.price_range, (Decimal("700"), Decimal("1000")))
        page = self.client.get(self.product.get_absolute_url())
        self.assertContains(page, "Minimum order: 10 pieces", html=False)
        self.assertContains(page, "50-99")
        self.assertIn(self.product, Product.objects.visible().wholesale())
        self.assertContains(self.client.get(reverse("catalog:wholesale")), self.product.name)


class ProductFormTests(MarketTestCase):
    def form(self, **changes):
        data = {"name": "Silk Dress", "sku": "T-1", "category": self.women.pk, "price": "1000", "status": "active",
                "new_stock": "0", "moq": "10", "unit": "piece", "sizes": [self.size.pk], "colors": [self.color.pk],
                "tiers-TOTAL_FORMS": "2", "tiers-INITIAL_FORMS": "0", "tiers-MIN_NUM_FORMS": "0",
                "tiers-MAX_NUM_FORMS": "8", "tiers-0-min_quantity": "50", "tiers-0-price": "800",
                "tiers-1-min_quantity": "100", "tiers-1-price": "700"}
        data.update(changes)
        self.client.force_login(self.admin)
        return self.client.post(reverse("dashboard:product", args=[self.product.pk]), data)

    def test_tiers_and_moq_are_saved_and_logged(self):
        response = self.form()
        self.assertRedirects(response, reverse("dashboard:product", args=[self.product.pk]))
        self.product.refresh_from_db()
        self.assertEqual(self.product.moq, 10)
        self.assertEqual([(t.min_quantity, t.price) for t in self.product.tiers], [(50, 800), (100, 700)])
        self.assertIn("price tiers", AuditLog.objects.filter(action="product_edit").latest("id").changes)

    def test_tier_must_be_above_the_minimum_and_get_cheaper(self):
        self.assertContains(self.form(**{"tiers-0-min_quantity": "5"}), "more than the minimum order quantity")
        self.assertContains(self.form(**{"tiers-1-price": "900"}), "must be lower than the price before it")
        self.assertContains(self.form(**{"tiers-0-price": "1000"}), "must be lower than the price before it")
        self.assertFalse(PriceTier.objects.exists())


class HomepageTests(MarketTestCase):
    def test_earlier_marketplace_sections_still_render_when_switched_on(self):
        switch_on("market_search", "market_trust", "market_categories", "market_grid", "market_signin")
        page = self.client.get("/")
        for text in ("Find gadgets, electronics and everyday products", "Categories for you", "Recommended for you",
                     "Sold by", "Sign in for a more personal sourcing experience"):
            self.assertContains(page, text)
        self.assertContains(page, self.product.name)
        self.assertContains(self.client.get(reverse("catalog:category", args=["women"])), self.product.name)

    def test_no_badge_or_sales_figure_is_invented(self):
        page = self.client.get("/").content.decode()
        self.assertNotIn("mk-verified", page)
        self.assertNotIn(" sold<", page)
        self.assertNotIn(" yr", page)
        self.order(expected_goods="1000")
        self.assertNotContains(self.client.get("/"), " sold<")  # the compact homepage card has no sales line
        switch_on("market_trending")  # the earlier rows still count real sales only
        self.assertContains(self.client.get("/"), "1 sold")

    def test_load_more_returns_the_next_cards_only(self):
        for n in range(5):  # 6 products with self.product: 4 on page one, 2 on page two
            Product.objects.create(name=f"Lamp {n}", sku=f"L-{n}", category=self.women, price=100)
        response = self.client.get(reverse("marketplace:grid") + "?page=2", HTTP_X_REQUESTED_WITH="fetch")
        self.assertContains(response, "data-product=", count=2)
        self.assertContains(response, "data-pick=", count=2)  # the same card, size picker and message button
        self.assertContains(response, "pcard__chat", count=2)
        self.assertNotContains(response, "<html")
        self.assertContains(self.client.get(reverse("marketplace:grid") + "?page=2"), "<html")

    def test_browsing_history_shows_on_the_homepage(self):
        switch_on("market_categories")
        self.client.get(self.product.get_absolute_url())
        self.assertContains(self.client.get("/"), "Recently viewed")

    def test_header_flyout_lists_categories(self):
        page = self.client.get(reverse("core:about"))
        self.assertContains(page, "All Categories")
        self.assertContains(page, self.women.name)


class SingleStoreTests(MarketTestCase):
    """The store sells everything itself: the supplier pages, sign-up and verification are gone."""

    def test_old_supplier_addresses_are_gone(self):
        self.client.force_login(self.seller)
        for path in ["/suppliers/", "/sell/", "/supplier-centre/", "/supplier-centre/join/",
                     "/supplier-centre/verification/", "/supplier-centre/products/"]:
            self.assertEqual(self.client.get(path).status_code, 404, path)
        admin = Client()
        admin.force_login(self.admin)
        for path in ["/dashboard/verification/", "/dashboard/manage/supplier-companies/"]:
            self.assertEqual(admin.get(path).status_code, 404, path)

    def test_no_supplier_wording_on_the_shop_or_the_dashboard(self):
        pages = [self.client.get(url).content.decode() for url in ["/", self.product.get_absolute_url(), "/about/"]]
        admin = Client()
        admin.force_login(self.admin)
        pages += [admin.get(url).content.decode() for url in ["/dashboard/", "/dashboard/products/new/"]]
        for page in pages:
            for text in ["Verified suppliers", "Sell on", "Supplier centre", "Become a supplier", "Contact supplier"]:
                self.assertNotIn(text, page)

    def test_every_product_is_sold_by_the_store(self):
        page = self.client.get(self.product.get_absolute_url()).content.decode()
        self.assertNotIn("Verified supplier", page)
        self.assertFalse(hasattr(Product, "supplier"))


class CardSliderTests(MarketTestCase):
    def add_photos(self, n, product=None):
        product = product or self.product
        return [product.images.create(image=photo(f"p{i}.png"), alt_text=f"View {i}", order=i) for i in range(n)]

    def test_every_card_has_its_own_slider_with_arrows_dots_and_lazy_extra_photos(self):
        self.add_photos(6)
        other = Product.objects.create(name="Desk Lamp", sku="L-1", category=self.women, price=500)
        self.add_photos(1, other)
        page = self.client.get(reverse("catalog:category", args=["women"])).content.decode()
        # The category page uses the homepage card: one photo track per card, never shared.
        self.assertEqual(page.count('class="pcard__photo" data-loop="manual"'), 2)
        self.assertEqual(page.count('class="loop__slide"'), 7)
        self.assertEqual(page.count("pcard__step--prev"), 1)  # the one-photo card has no arrows
        self.assertEqual(page.count("data-src="), 5)  # only the first photo loads with the page

    def test_the_same_file_is_never_shown_twice(self):
        first = self.add_photos(2)[0]
        self.product.images.create(image=first.image.name, order=5)
        self.assertEqual(len(self.product.gallery), 2)

    def test_rating_shows_only_with_approved_reviews(self):
        url = reverse("catalog:category", args=["women"])
        self.assertContains(self.client.get(url), "No reviews yet")
        review = self.product.reviews.create(user=self.seller, rating=4, body="Good")
        buy(self.seller, self.product)
        self.assertContains(self.client.get(url), "No reviews yet")
        review.is_approved = True
        review.save()
        self.assertContains(self.client.get(url), "(1 review)")

    def test_add_to_cart_on_the_card_orders_the_minimum(self):
        self.wholesale()
        switch_on("shop_catalogue")
        self.assertContains(self.client.get(reverse("catalog:size_picker", args=[self.product.slug])), 'name="quantity" value="10"')
        self.assertContains(self.client.get("/"), "Minimum order: 10")
        # The message button of the card is about this very product.
        self.assertContains(self.client.get("/"), reverse("marketplace:contact", args=[self.product.slug]))
        self.assertContains(self.client.get(self.product.get_absolute_url()),
                            reverse("marketplace:contact", args=[self.product.slug]))

    def test_category_grid_uses_the_homepage_card_with_its_photos(self):
        self.add_photos(3)
        page = self.client.get(reverse("catalog:category", args=["women"])).content.decode()
        card = page.split(f'data-product="{self.product.pk}"')[1].split("</article>")[0]
        self.assertEqual(card.count('class="loop__slide"'), 3)
        self.assertIn('data-loop-step="1"', card)


class PhotoManagerTests(MarketTestCase):
    def setUp(self):
        super().setUp()
        self.photos = [self.product.images.create(image=photo(f"p{i}.png"), order=i) for i in range(3)]
        self.url = reverse("dashboard:product_photos", args=[self.product.pk])

    def data(self, **changes):
        data = {"photos-TOTAL_FORMS": "3", "photos-INITIAL_FORMS": "3", "photos-MIN_NUM_FORMS": "0",
                "photos-MAX_NUM_FORMS": "1000", "name": "Changed name", "price": "1"}
        for i, p in enumerate(self.photos):
            data.update({f"photos-{i}-id": p.pk, f"photos-{i}-order": i, f"photos-{i}-alt_text": "", f"photos-{i}-view": ""})
        data.update(changes)
        return data

    def order(self):
        return list(self.product.images.order_by("order").values_list("pk", flat=True))

    def test_reorder_main_photo_alt_text_and_nothing_else_changes(self):
        self.client.force_login(self.admin)
        a, b, c = (p.pk for p in self.photos)
        response = self.client.post(self.url, self.data(**{
            "photos-0-order": "2", "photos-2-order": "0", "photos-1-alt_text": "Side view of the dress",
            "primary": str(b)}))
        self.assertRedirects(response, self.url)
        self.assertEqual(self.order(), [b, c, a])
        self.assertEqual(self.product.images.get(pk=b).alt_text, "Side view of the dress")
        self.product.refresh_from_db()
        self.assertEqual((self.product.name, self.product.price), ("Silk Dress", Decimal("1000")))
        self.assertTrue(AuditLog.objects.filter(action="product_photos").exists())

    def test_add_replace_remove_and_arrange_by_view(self):
        self.client.force_login(self.admin)
        a, b, c = (p.pk for p in self.photos)
        old_name = self.photos[1].image.name
        self.client.post(self.url, self.data(**{
            "photos-0-view": "packaging", "photos-1-view": "front", "photos-2-DELETE": "on",
            "photos-1-image": photo("new.png"), "new_images": [photo("x.png"), photo("y.png")], "arrange": "1"}))
        order = self.order()
        self.assertEqual(len(order), 4)
        self.assertEqual(order[:2], [b, a])  # front before packaging; photos without a view go last
        self.assertNotEqual(self.product.images.get(pk=b).image.name, old_name)
        self.assertFalse(self.product.images.filter(pk=c).exists())

    def test_only_staff_who_may_change_products_can_manage_photos(self):
        self.client.force_login(self.member("Customer Support", "support@example.com"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_card_preview_may_be_framed_by_the_dashboard_only(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url), "Card preview")
        preview = self.client.get(reverse("dashboard:card_preview", args=[self.product.pk]))
        self.assertEqual(preview["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("frame-ancestors 'self'", preview["Content-Security-Policy"])
        self.assertContains(preview, 'data-count="3"')
        self.assertIn("frame-ancestors 'none'", self.client.get(self.url)["Content-Security-Policy"])
        self.assertEqual(self.client.get(self.url)["X-Frame-Options"], "DENY")
