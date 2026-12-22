"""Sneakers as the first category, the product page, customer reviews from My Orders and the product page, and
sales for chosen products, New Arrivals or all products. Run with: python manage.py test tests.test_sneakers_reviews_offers"""
import io
import re
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Category, Product, Review
from apps.core.models import Banner
from apps.marketing import services
from apps.marketing.models import Promotion
from apps.marketplace import menu
from apps.orders.models import OrderItem

from .test_footwear import ShoeCase
from .shopper import signed_in

STYLES = ["Retro Court & Gum-Sole", "Classic Court & Leather", "Suede Sneakers", "Canvas Sneakers", "Platform Sneakers",
          "Chunky & Layered Sneakers", "Skate Sneakers", "Basketball Sneakers", "Running & Mesh Sneakers",
          "Walking & Training Sneakers", "Slip-On Sneakers", "Everyday Sneakers"]


class SneakerCase(ShoeCase):
    def setUp(self):
        super().setUp()
        self.court = self.shoe("Classic Court Low", "sneakers-classic-court-leather", 4200,
                               {(40, "Black"): 3, (41, "Black"): 0, (42, "Brown"): 2})
        self.skate = self.shoe("Skate Sneaker", "sneakers-skate", 3600, {(42, "Black"): 4}, cut="mid")
        self.old = self.shoe("Men's Trainer", "men-sneakers", 3100, {(43, "Black"): 1})  # a sneaker filed under Men
        menu.clear()
        cache.clear()


class NavigationAndCatalogueTests(SneakerCase):
    def bar(self, page):
        start = page.index("data-nav-cats")
        return [re.sub(r"<[^>]+>", "", item).strip()
                for item in re.findall(r"<li[^>]*>(.*?)</li>", page[start:page.index("</ul>", start)], re.S)]

    def test_category_bar_order_with_all_categories_first(self):
        self.shoe("Oxford", "men-oxford-shoes", 5000, {(42, "Black"): 1}, is_new_arrival=True, discount_price=4500)
        page = self.client.get("/").content.decode()
        self.assertEqual(self.bar(page), ["All Categories", "Sneakers", "Men", "Women", "Sandals", "Formal",
                                          "New Arrivals", "Offers"])
        self.assertLess(page.index("mk-allcats__button"), page.index("data-nav-cats"))  # the desktop flyout, far left
        # Shop by Category is built from the same departments, in this order (its tiles need photos).
        self.assertEqual([t["slug"] for t in menu.build()["tree"]][:3], ["sneakers", "men", "women"])
        menu_panel = page[page.index('id="menu"'):page.index("</dialog>", page.index('id="menu"'))]
        self.assertLess(menu_panel.index(">Sneakers"), menu_panel.index(">Men"))
        self.assertIn("?sub=sneakers-skate", menu_panel)  # its styles are one tap away

    def test_twelve_styles_and_the_full_sneaker_catalogue(self):
        department = Category.objects.get(slug="sneakers")
        self.assertEqual((department.order, department.needs_size, department.parent), (0, True, None))
        self.assertEqual(list(department.children.values_list("name", flat=True)), STYLES)
        self.assertEqual(set(department.children.values_list("style", flat=True)), {"sneakers"})
        self.assertEqual(self.found("/shop/sneakers/"), {"Classic Court Low", "Skate Sneaker", "Men's Trainer"})
        self.assertEqual(self.found("/shop/sneakers/", sub="sneakers-skate"), {"Skate Sneaker"})
        self.assertEqual(self.found("/shop/men/"), {"Two-Strap Sandal", "Men's Trainer"})  # Men keeps its own
        # Filters: available EU size, colour, price, stock and shoe height (only shown once a product has one).
        size = lambda n: __import__("apps.catalog.models", fromlist=["Size"]).Size.objects.get(name=str(n)).pk
        self.assertEqual(self.found("/shop/sneakers/", size=size(41)), set())  # sold out
        self.assertEqual(self.found("/shop/sneakers/", size=size(42), color=self.brown.pk), {"Classic Court Low"})
        self.assertEqual(self.found("/shop/sneakers/", max=3700), {"Skate Sneaker", "Men's Trainer"})
        self.assertEqual(self.found("/shop/sneakers/", cut="mid"), {"Skate Sneaker"})
        page = self.client.get("/shop/sneakers/")
        self.assertEqual(page.context["all_cuts"], [("mid", "Mid-top")])
        self.assertContains(page, 'name="cut" value="mid"')
        self.assertEqual(self.client.get("/shop/women/").context["all_cuts"], [])
        # An empty style stays in the dashboard but is not offered to shoppers.
        self.assertNotIn("sneakers-canvas", [c.slug for c in page.context["children"]])

    def test_sneakers_hero_comes_first_and_can_be_edited(self):
        Banner.objects.all().delete()  # test database only
        call_command("hero_campaigns", "--apply", stdout=io.StringIO())
        live = list(Banner.objects.live().filter(placement="hero").order_by("order", "id"))
        self.assertEqual([b.setup_key for b in live], ["sneakers", "men", "women", "sandals"])
        sneakers = live[0]
        self.assertEqual((sneakers.title, sneakers.button_text, sneakers.link), ("Sneakers", "Shop Sneakers", "/shop/sneakers/"))
        self.assertTrue(sneakers.image.name and sneakers.mobile_image.name)
        page = self.client.get("/").content.decode()
        hero = page[page.index("data-hero-slider"):page.index("</section>", page.index("data-hero-slider"))]
        self.assertIn("is-current", hero.split("data-hs-slide")[0].rsplit("<article", 1)[1])
        self.assertIn('aria-label="1 of 4: Sneakers"', hero)
        self.assertLess(hero.index('<span class="hs-tab__short">Sneakers</span>'), hero.index('hs-tab__short">Men<'))
        self.assertIn('href="/shop/sneakers/" draggable="false">Shop Sneakers<', hero)
        self.assertIn("data-hs-go=\"1\"", hero)
        # Banners & Sliders in the dashboard edits it like any other slide.
        self.client.force_login(User.objects.create_superuser("+8801700000019", "pass-word-123"))
        url = reverse("dashboard:crud_edit", args=["banners", sneakers.pk])
        self.assertContains(self.client.get(url), 'name="mobile_image"')
        self.client.post(url, {"placement": "hero", "title": "Sneaker Week", "subtitle": "", "button_text": "Shop Sneakers",
                               "link": "/shop/sneakers/", "text_tone": "dark", "tab_label": "Sneakers", "eyebrow": "",
                               "order": 0, "starts_at": "", "ends_at": "", "is_active": "on"})
        self.client.logout()
        self.assertContains(self.client.get("/"), "<h2>Sneaker Week</h2>")


class ProductPageTests(SneakerCase):
    def test_two_columns_buy_box_and_tabs(self):
        page = self.client.get(self.court.get_absolute_url())
        html = page.content.decode()
        buy = html[html.index('class="pdp-buy"'):html.index("</form>", html.index('class="pdp-buy"'))]
        order = [buy.index(t) for t in ('class="pdp-title"', 'data-unit-price', 'data-group="Colour"',
                                        'data-group="Size"', 'data-stock', 'name="quantity"', "data-total",
                                        ">Add to Cart</button>", ">Buy Now</button>", 'class="pdp-message"',
                                        'class="pdp-assure"')]
        self.assertEqual(order, sorted(order))
        self.assertRegex(buy, r"Add to Cart</button>\s*<button class=\"pdp-actions__buy\" name=\"buy_now\"")
        tabs = re.findall(r'role="tab" data-pdp-tab="([a-z-]+)"', html)
        self.assertEqual(tabs, ["specifications", "size-guide", "description", "reviews"])
        self.assertLess(html.index('class="pdp__grid"'), html.index("data-pdp-tabs"))
        self.assertIn("<td>Classic Court &amp; Leather</td>", html)
        self.assertIn("<td>40, 42</td>", html)  # EU sizes really in stock
        self.assertNotIn("Demo product", html)
        # Stock per variant, sold-out choices disabled by the page script from this data; the server checks again.
        variants = {v["o"]["Size"]: v["stock"] for v in __import__("json").loads(page.context["variants_json"])}
        self.assertEqual(variants, {"40": 3, "41": 0, "42": 2})
        gone = self.variant(self.court, 41, "Black")
        answer = self.client.post(reverse("cart:add"), {"variant": gone.pk, "quantity": 1, "buy_now": "1"},
                                  HTTP_X_REQUESTED_WITH="fetch").json()
        self.assertFalse(answer["ok"])

    def test_related_shoes_use_the_homepage_cards(self):
        html = self.client.get(self.court.get_absolute_url()).content.decode()
        related = html[html.index("Related Shoes"):]
        self.assertIn(f'data-product="{self.skate.pk}"', related)
        card = related.split(f'data-product="{self.skate.pk}"')[1].split("</article>")[0]
        for part in ('data-loop="manual"', 'class="pcard__chat"', 'class="heart"', ">Add to Cart<", ">Buy Now<"):
            self.assertIn(part, card)


class ReviewTests(SneakerCase):
    def setUp(self):
        super().setUp()
        self.buyer = User.objects.create_user("buyer@example.com", "pass-word-123", first_name="Nadia")
        self.delivered = self.order(self.variant(self.court, 40, "Black"), user=self.buyer)
        self.client.force_login(self.buyer)

    def post(self, product=None, **data):
        product = product or self.court
        return self.client.post(reverse("catalog:review", args=[product.slug]),
                                {"rating": 5, "title": "", "body": "Fits true to size.", **data})

    def test_write_a_review_from_my_orders_and_the_product_page(self):
        order_page = self.client.get(self.delivered.get_absolute_url())
        self.assertContains(order_page, f'data-review="{reverse("catalog:review", args=[self.court.slug])}"', count=1)
        self.assertContains(order_page, 'id="review-dialog"', count=1)
        product_page = self.client.get(self.court.get_absolute_url())
        self.assertContains(product_page, "data-review=", count=1)
        self.assertContains(product_page, 'id="review-dialog"', count=1)
        self.assertContains(product_page, "No reviews yet")
        # Sent from My Orders, it comes back there, waiting for approval on both pages.
        response = self.post(next=self.delivered.get_absolute_url())
        self.assertRedirects(response, self.delivered.get_absolute_url(), fetch_redirect_response=False)
        review = Review.objects.get()
        self.assertEqual((review.user, review.rating, review.is_approved), (self.buyer, 5, False))
        for url in (self.delivered.get_absolute_url(), self.court.get_absolute_url()):
            page = self.client.get(url)
            self.assertContains(page, "Your review is waiting for approval")
            self.assertNotContains(page, "data-review=")
        self.assertContains(self.client.get(self.court.get_absolute_url()), "No reviews yet")  # not counted yet
        Review.objects.update(is_approved=True)
        page = self.client.get(self.court.get_absolute_url())
        self.assertContains(page, "Verified purchase")
        self.assertEqual((page.context["rating"]["count"], page.context["rating"]["average"]), (1, 5))
        self.assertContains(self.client.get(self.delivered.get_absolute_url()), "Your review is published")

    def test_the_server_refuses_customers_who_cannot_review(self):
        self.assertNotContains(self.client.get(self.skate.get_absolute_url()), "data-review=")  # never bought
        self.post(self.skate)
        pending = self.order(self.variant(self.skate, 42, "Black"), status="shipped", user=self.buyer)
        self.assertNotContains(self.client.get(pending.get_absolute_url()), "data-review=")  # not delivered yet
        self.post(self.skate)
        returned = self.order(self.variant(self.skate, 42, "Black"), user=self.buyer)
        OrderItem.objects.filter(order=returned).update(returned_quantity=1)
        self.assertNotContains(self.client.get(returned.get_absolute_url()), "data-review=")  # sent back
        self.post(self.skate)
        self.assertFalse(Review.objects.exists())
        # Someone else's delivered order of this product gives no right to review it.
        other = User.objects.create_user("other@example.com", "pass-word-123")
        self.client.force_login(other)
        self.assertNotContains(self.client.get(self.court.get_absolute_url()), "data-review=")
        self.post()
        self.assertEqual(self.client.get(self.delivered.get_absolute_url()).status_code, 404)
        self.assertFalse(Review.objects.exists())
        self.client.logout()
        self.assertNotContains(self.client.get(self.court.get_absolute_url()), "data-review=")
        self.assertEqual(self.post().status_code, 302)  # to sign in
        self.assertFalse(Review.objects.exists())

    def test_one_review_per_product_and_a_safe_way_back(self):
        response = self.post(next="https://example.com/")
        self.assertRedirects(response, self.court.get_absolute_url() + "#reviews", fetch_redirect_response=False)
        self.post(body="Second try")
        self.assertEqual(list(Review.objects.values_list("body", flat=True)), ["Fits true to size."])
        self.post(rating=9)  # out of range, refused by the form


class OfferTests(SneakerCase):
    CHECKOUT = {"full_name": "Test Buyer", "phone": "01712345678", "address": "1 Test Road", "area": "Banani",
                "district": "Dhaka", "payment_method": "cod"}

    def sale(self, scope, products=(), minutes=60, **extra):
        now = timezone.now()
        sale = Promotion.objects.create(name=f"{scope} sale", scope=scope, kind="percent", value=10,
                                        starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(minutes=minutes),
                                        **extra)
        sale.products.set(products)
        services.start(sale)
        return sale

    def prices(self):
        return dict(Product.objects.values_list("name", "discount_price"))

    def test_one_product_new_arrivals_and_all_products(self):
        Product.objects.filter(pk=self.skate.pk).update(is_new_arrival=True)
        chosen = self.sale(Promotion.Scope.CHOSEN, [self.court])
        self.assertEqual({k: v for k, v in self.prices().items() if v}, {"Classic Court Low": Decimal("3780")})
        services.stop(chosen)
        new = self.sale(Promotion.Scope.NEW)
        self.assertEqual({k: v for k, v in self.prices().items() if v}, {"Skate Sneaker": Decimal("3240")})
        # A New Arrival on offer is in both rows, with the Offer badge, the sale price and the saving below it.
        cache.clear()
        page = self.client.get("/").content.decode()
        for row in ("shop_new", "shop_deals"):
            section = page[page.index(f'id="{row}"'):]
            card = section[:section.index("</section>")].split(f'data-product="{self.skate.pk}"')[1].split("</article>")[0]
            self.assertIn("pcard__flag--offer", card)
            self.assertIn('<p class="pcard__price is-sale"><b class="pcard__now">৳3,240</b><span class="pcard__off">'
                          '<span class="sr-only">Regular price ৳3,600, </span>10% Off</span></p>', card)
        services.stop(new)
        everything = self.sale(Promotion.Scope.ALL)
        self.assertEqual(everything.items.count(), Product.objects.filter(status="active").count())
        self.assertTrue(all(self.prices().values()))
        services.stop(everything)
        self.assertFalse(any(self.prices().values()))  # every regular price is back

    def test_the_form_offers_the_three_scopes(self):
        self.client.force_login(User.objects.create_superuser("+8801700000029", "pass-word-123"))
        now = timezone.now()
        data = {"name": "Eid", "kind": "percent", "value": 15, "starts_at": (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),
                "ends_at": (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")}
        response = self.client.post(reverse("dashboard:promotion_new"), {**data, "scope": "chosen"})
        self.assertContains(response, "Choose categories or products for the sale")
        self.client.post(reverse("dashboard:promotion_new"), {**data, "scope": "new"})
        self.assertEqual(Promotion.objects.get().scope, "new")
        staff = User.objects.create_user("+8801700000039", "pass-word-123", is_staff=True)  # no sales permission
        self.client.force_login(staff)
        self.client.post(reverse("dashboard:promotion_new"), {**data, "name": "Not allowed", "scope": "all"})
        self.assertEqual(Promotion.objects.count(), 1)

    def test_cart_and_checkout_use_the_offer_and_an_expired_one_is_never_charged(self):
        self.sale(Promotion.Scope.CHOSEN, [self.court], minutes=60)
        chosen = self.variant(self.court, 40, "Black")
        self.client.post(reverse("cart:add"), {"variant": chosen.pk, "quantity": 2})
        self.assertEqual(self.client.get(reverse("cart:detail")).context["prices"]["goods"], Decimal("7560"))
        signed_in(self.client)
        self.assertEqual(self.client.get(reverse("orders:checkout")).context["prices"]["goods"], Decimal("7560"))
        signed_in(self.client)
        self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "7560"})
        placed = OrderItem.objects.get()
        self.assertEqual((placed.unit_price, placed.order.subtotal), (Decimal("3780"), Decimal("7560")))
        # The sale ends; the next checkout charges the regular price even before the minute job runs.
        Promotion.objects.update(ends_at=timezone.now() - timedelta(seconds=1))
        self.client.post(reverse("cart:add"), {"variant": chosen.pk, "quantity": 1})
        signed_in(self.client)
        self.assertEqual(self.client.get(reverse("orders:checkout")).context["prices"]["goods"], Decimal("4200"))
        self.assertEqual(Promotion.objects.get().status, "ended")
        self.assertIsNone(Product.objects.get(pk=self.court.pk).discount_price)
        signed_in(self.client)
        response = self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "3780"})
        self.assertEqual(OrderItem.objects.count(), 1)  # the old sale price is refused
        signed_in(self.client)
        self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "4200"})
        self.assertEqual(sorted(OrderItem.objects.values_list("unit_price", flat=True)), [Decimal("3780"), Decimal("4200")])
        placed.refresh_from_db()
        self.assertEqual(placed.order.subtotal, Decimal("7560"))  # the earlier order keeps its total
