"""The homepage built from the owner's design: section order, New Arrivals and Offers sliders, the size picker and
message button on every card, More Products with Load more, and the Messages link in the header.
Run with: python manage.py test tests.test_home_sliders"""
import json
import re

from django.core.cache import cache
from django.urls import reverse

from apps.accounts.models import User
from apps.cart.models import CartItem
from apps.catalog.models import Inventory, Product
from apps.marketplace.models import Conversation
from apps.marketplace.selectors import GRID_PAGE

from .test_footwear import ShoeCase
from .shopper import signed_in


def products_in(html):
    return re.findall(r'data-product="(\d+)"', html)


class HomeSliderTests(ShoeCase):
    def page(self):
        return self.client.get("/").content.decode()

    def section(self, key):
        page = self.page()
        start = page.index(f'id="{key}"')
        return page[start:page.index("</section>", start)]

    def card(self, html, product):
        return html.split(f'data-product="{product.pk}"')[1].split("</article>")[0]

    def names(self, key):
        return [Product.objects.get(pk=pk).name for pk in products_in(self.section(key))]

    def test_sections_follow_the_design(self):
        Product.objects.filter(pk=self.sandal.pk).update(is_new_arrival=True)
        Product.objects.filter(pk=self.pump.pk).update(discount_price=3000)
        page = self.page()
        order = ["Shop by Size</h2>", "New Arrivals</h2>", "Shop Collections</h2>", "Offers</h2>",
                 "More Products</h2>", 'aria-label="Customer services"', "<footer"]
        found = [page.index(text) for text in order]
        self.assertEqual(found, sorted(found))
        self.assertEqual(re.findall(r'aria-label="EU size (\d+)"', page), ["37", "42", "43"])  # 38 is sold out; EU 37 to 44

    def test_new_products_lead_and_numbered_ones_keep_their_place(self):
        Product.objects.filter(pk=self.sandal.pk).update(is_new_arrival=True, slider_order=2)
        Product.objects.filter(pk=self.pump.pk).update(is_new_arrival=True, slider_order=1)
        self.assertEqual(self.names("shop_new"), ["Plain Pump", "Two-Strap Sandal"])
        self.shoe("Just In", "men-slides", 900, {(42, "Black"): 2}, is_new_arrival=True)
        self.shoe("Draft", "men-slides", 900, {(42, "Black"): 2}, is_new_arrival=True, status="draft")
        self.assertEqual(self.names("shop_new"), ["Just In", "Plain Pump", "Two-Strap Sandal"])

    def test_new_arrivals_and_offers_rows_move_by_themselves(self):
        Product.objects.filter(pk=self.sandal.pk).update(is_new_arrival=True)
        Product.objects.filter(pk=self.pump.pk).update(discount_price=3000)
        page = self.page()
        self.assertEqual(re.findall(r'id="(\w+)" data-scroller data-row-autoplay', page), ["shop_new", "shop_deals"])

    def test_offers_need_an_active_discount(self):
        self.assertNotIn('id="shop_deals"', self.page())
        Product.objects.filter(pk=self.pump.pk).update(discount_price=3000)
        self.assertEqual(self.names("shop_deals"), ["Plain Pump"])
        self.assertIn('href="/sale/"', self.section("shop_deals"))

    def test_shop_by_size_lists_37_to_44_and_links_only_to_stock(self):
        self.shoe("Small Boot", "women-pumps", 900, {(36, "Black"): 4, (40, "Black"): 1})
        page = self.page()
        self.assertEqual(re.findall(r'aria-label="EU size (\d+)"', page), ["37", "40", "42", "43"])
        box = page[page.index('class="st-sizes__pick"'):].split("</ul>")[0]
        self.assertEqual(re.findall(r'title="Sold out">(\d+)<', box), ["38", "39", "41", "44"])
        self.assertNotIn(">36<", box)
        found = re.search(r'href="([^"]+)" aria-label="EU size 43"', page)[1]
        self.assertEqual(self.found(found), {"Two-Strap Sandal"})

    def picker(self, product, do="cart"):
        return self.client.get(reverse("catalog:size_picker", args=[product.slug]), {"do": do})

    def test_cards_have_two_buttons_for_the_same_picker_and_manual_photos(self):
        for product in (self.pump, self.sandal):
            card = self.card(self.section("catalogue"), product)
            self.assertIn(f'data-pick="{reverse("catalog:size_picker", args=[product.slug])}"', card)
            self.assertRegex(card, r"(?s)<button>Add to Cart<.*<button class=\"is-buy\" data-do=\"buy\">Buy Now<")
            self.assertNotIn("<select", card)
            self.assertNotRegex(card, "data-slide|mk-slider")
            self.assertIn('data-loop="manual"', card)  # photos move only when the shopper asks
            # wishlist in the corner group at the top, Message on its own at the lower right
            self.assertRegex(card, r'(?s)<div class="pcard__tools">.*?heart.*?</div>\s*<a class="pcard__chat"')
        Inventory.objects.filter(variant__product=self.pump).update(quantity=0)
        self.assertEqual(self.card(self.section("catalogue"), self.pump).count(" disabled>"), 2)

    def test_picker_offers_this_products_37_to_44_with_todays_stock(self):
        self.shoe("Boot", "women-pumps", 900, {(36, "Black"): 4, (38, "Black"): 0, (40, "Black"): 2})
        boot = Product.objects.get(name="Boot")
        page = self.picker(boot)
        options = {v["o"]["Size"]: (v["id"], v["stock"]) for v in json.loads(page.context["variants_json"])}
        self.assertEqual(options, {"38": (self.variant(boot, 38, "Black").pk, 0), "40": (self.variant(boot, 40, "Black").pk, 2)})
        self.assertContains(page, 'data-group="Size"', count=2)
        self.assertNotContains(page, 'data-group="Colour"')  # one colour: nothing to ask
        self.assertNotContains(page, ">36<")  # EU 36 is not sold online
        self.assertContains(page, ">Add to Cart</button>")
        buying = self.picker(boot, "buy")
        self.assertContains(buying, 'name="buy_now" value="1">Buy Now</button>')
        self.assertContains(self.picker(self.sandal), 'data-group="Colour"', count=2)
        Product.objects.filter(pk=boot.pk).update(status="draft")
        self.assertEqual(self.picker(boot).status_code, 404)

    def test_buy_now_in_the_picker_goes_to_checkout_and_checks_stock(self):
        add, fetch = reverse("cart:add"), {"HTTP_X_REQUESTED_WITH": "fetch"}
        good, gone = self.variant(self.sandal, 43, "Black"), self.variant(self.sandal, 43, "Brown")
        for variant in ("", gone.pk, 999999):
            answer = self.client.post(add, {"variant": variant, "quantity": 1, "buy_now": "1"}, **fetch).json()
            self.assertFalse(answer["ok"])
            self.assertNotIn("checkout", answer)
        self.assertFalse(CartItem.objects.exists())
        data = {"variant": good.pk, "quantity": 1, "buy_now": "1", "add_token": "press-1"}
        sign_in = f"{reverse('accounts:login')}?next=%2Fcheckout%2F"
        for _ in range(2):  # a guest: kept in the bag, then Log In and on to checkout; pressed twice, added once
            answer = self.client.post(add, data, **fetch).json()
            self.assertEqual((answer["ok"], answer["redirect"]), (True, sign_in))
            self.assertNotIn("checkout", answer)
        self.assertEqual([(i.variant, i.quantity) for i in CartItem.objects.all()], [(good, 1)])
        signed_in(self.client)  # the bag moves into the account
        self.assertContains(self.client.get(reverse("orders:checkout")), "Two-Strap Sandal")
        answer = self.client.post(add, {**data, "add_token": "press-2"}, **fetch).json()  # signed in: straight on
        self.assertEqual((answer["ok"], answer["checkout"]), (True, reverse("orders:checkout")))

    def test_photos_of_a_card_and_a_collection_are_their_own(self):
        for n in (1, 2):
            self.pump.images.create(image=f"products/pump-{n}.jpg", order=n)
        self.sandal.images.create(image="products/sandal.jpg")
        cache.clear()
        card = self.card(self.section("catalogue"), self.pump)
        self.assertEqual((card.count("loop__slide"), card.count("data-src")), (2, 1))  # the rest load when it is seen
        self.assertEqual(re.findall(r'data-loop-step="(-?1)"', card), ["-1", "1"])  # two photos: arrows
        single = self.card(self.section("catalogue"), self.sandal)
        self.assertEqual((single.count("loop__slide"), single.count("data-loop-step")), (1, 0))  # one photo: none
        tiles = {t["slug"]: [p.image.name for p in t["photos"]] for t in self.client.get("/").context["collections"]}
        self.assertEqual(tiles, {"men": ["products/sandal.jpg"], "women": ["products/pump-1.jpg", "products/pump-2.jpg"]})

    def test_a_chosen_size_goes_into_the_bag_and_the_server_still_checks_stock(self):
        add = reverse("cart:add")
        good, gone = self.variant(self.pump, 37, "Black"), self.variant(self.pump, 38, "Black")
        fetch = {"HTTP_X_REQUESTED_WITH": "fetch"}
        self.assertFalse(self.client.post(add, {"variant": "", "quantity": 1}, **fetch).json()["ok"])
        self.assertFalse(self.client.post(add, {"variant": gone.pk, "quantity": 1}, **fetch).json()["ok"])
        self.assertTrue(self.client.post(add, {"variant": good.pk, "quantity": 1}, **fetch).json()["ok"])
        self.assertEqual([i.variant for i in CartItem.objects.all()], [good])

    def test_load_more_starts_with_other_products_and_never_repeats_one(self):
        Product.objects.filter(pk=self.sandal.pk).update(is_new_arrival=True)
        for n in range(2 * GRID_PAGE):
            self.shoe(f"Slide {n}", "men-slides", 900, {(42, "Black"): 1})
        html = self.section("catalogue")
        ids = products_in(html)
        self.assertEqual(len(ids), GRID_PAGE)
        self.assertNotIn(str(self.sandal.pk), ids)  # already in New Arrivals, so it waits for the end
        self.assertRegex(html, r"data-more-end hidden")
        url = re.search(r'href="([^"]+)" data-more>', html)[1]
        while url:
            more = self.client.get(url, HTTP_X_REQUESTED_WITH="fetch").content.decode()
            ids += products_in(more)
            found = re.search(r'data-next href="([^"]+)"', more)
            url = found and found[1]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {str(pk) for pk in Product.objects.visible().values_list("pk", flat=True)})
        self.assertEqual(ids[-1], str(self.sandal.pk))

    def test_without_another_batch_view_all_is_shown(self):
        html = self.section("catalogue")
        self.assertNotIn("data-more>", html)
        self.assertRegex(html, r'href="/shop/footwear/" data-more-end>View All Products')

    def test_message_button_asks_for_sign_in_and_returns_to_the_same_product(self):
        contact = reverse("marketplace:contact", args=[self.pump.slug])
        self.assertIn(f'href="{contact}"', self.card(self.section("catalogue"), self.pump))
        self.assertRedirects(self.client.get(contact), f'{reverse("accounts:login")}?next={contact}')
        rina = User.objects.create_user("rina@example.com", "x")
        self.client.force_login(rina)
        self.assertContains(self.client.get(contact), "Plain Pump")
        self.client.post(contact, {"kind": "chat", "body": "Is 38 coming back?"})
        conversation = Conversation.objects.get()
        self.assertEqual((conversation.buyer, conversation.product), (rina, self.pump))
        self.assertRedirects(self.client.get(contact), conversation.get_absolute_url())  # the same chat opens again

    def test_header_messages_open_the_inbox(self):
        inbox = reverse("marketplace:inbox")
        self.assertIn(f'class="mk-tool" href="{inbox}" aria-label="Messages"', self.page())
        self.assertRedirects(self.client.get(inbox), f'{reverse("accounts:login")}?next={inbox}')
