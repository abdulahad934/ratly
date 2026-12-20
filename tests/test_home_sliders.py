"""The homepage built from the owner's design: section order, New Arrivals and Offers sliders, the size list and
message button on every card, More Products with Load more, and the Messages link in the header.
Run with: python manage.py test tests.test_home_sliders"""
import re

from django.urls import reverse

from apps.accounts.models import User
from apps.cart.models import CartItem
from apps.catalog.models import Product
from apps.marketplace.models import Conversation
from apps.marketplace.selectors import GRID_PAGE

from .test_footwear import ShoeCase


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
        self.assertEqual(re.findall(r'aria-label="EU size (\d+)"', page), ["37", "42", "43"])  # 38 is sold out

    def test_new_products_lead_and_numbered_ones_keep_their_place(self):
        Product.objects.filter(pk=self.sandal.pk).update(is_new_arrival=True, slider_order=2)
        Product.objects.filter(pk=self.pump.pk).update(is_new_arrival=True, slider_order=1)
        self.assertEqual(self.names("shop_new"), ["Plain Pump", "Two-Strap Sandal"])
        self.shoe("Just In", "men-slides", 900, {(42, "Black"): 2}, is_new_arrival=True)
        self.shoe("Draft", "men-slides", 900, {(42, "Black"): 2}, is_new_arrival=True, status="draft")
        self.assertEqual(self.names("shop_new"), ["Just In", "Plain Pump", "Two-Strap Sandal"])

    def test_offers_need_an_active_discount(self):
        self.assertNotIn('id="shop_deals"', self.page())
        Product.objects.filter(pk=self.pump.pk).update(discount_price=3000)
        self.assertEqual(self.names("shop_deals"), ["Plain Pump"])
        self.assertIn('href="/sale/"', self.section("shop_deals"))

    def test_size_list_has_the_real_options_and_disables_sold_out_ones(self):
        html = self.section("catalogue")
        pump, sandal = self.card(html, self.pump), self.card(html, self.sandal)
        self.assertIn(f'<option value="{self.variant(self.pump, 37, "Black").pk}">37</option>', pump)
        self.assertIn(f'<option value="{self.variant(self.pump, 38, "Black").pk}" disabled>38 (sold out)</option>', pump)
        self.assertIn("Black / 43</option>", sandal)  # two colours, so the colour is named
        self.assertIn('disabled>Brown / 43 (sold out)</option>', sandal)
        for card in (pump, sandal):
            self.assertIn(">Choose Size</option>", card)
            self.assertIn("Add to Cart", card)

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
