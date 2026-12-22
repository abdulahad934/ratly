"""Shop Collections tiles, the Offers row, a New Arrivals offer from start to checkout, and EU sizes 37 to 44.
Run with: python manage.py test tests.test_collections_offers_sizes"""
import json
import re
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import EU_SIZES, Product, Size
from apps.marketing.models import Promotion
from apps.orders.models import OrderItem

from .test_sneakers_reviews_offers import OfferTests, SneakerCase
from .shopper import signed_in


class Case(SneakerCase):
    """The sale and checkout helpers of OfferTests, without running its tests again."""
    CHECKOUT = OfferTests.CHECKOUT
    sale = OfferTests.sale


def card(page, row, product):
    section = page[page.index(f'id="{row}"'):]
    return section[:section.index("</section>")].split(f'data-product="{product.pk}"')[1].split("</article>")[0]


class CollectionsAndOffersRowTests(Case):
    def test_collection_tiles_keep_the_words_apart_from_the_photos(self):
        page = self.client.get("/").content.decode()
        start = page.index('class="st-collections"')
        tiles = re.findall(r'<li class="st-col[^"]*">(.*?)</li>', page[start:page.index("</ul>", start)], re.S)
        self.assertGreaterEqual(len(tiles), 1)
        for tile in tiles:
            self.assertRegex(tile, r'<span class="st-col__text"><b>[^<]+ Collection</b><small>[^<]+</small>'
                                   r'<span class="st-col__cta">Shop [^<]+</span></span>\s*<span class="st-col__media">')
            self.assertNotIn("st-col__scene", tile)  # no picture behind the text
            self.assertNotIn("data-loop-step", tile)  # the photos take turns by themselves, without arrows
        self.assertIn("<b>Women’s Collection</b><small>Heels, flats and sandals</small>", page)

    def test_offers_row_moves_by_itself_like_new_arrivals(self):
        Product.objects.filter(pk=self.skate.pk).update(is_new_arrival=True)
        self.sale(Promotion.Scope.CHOSEN, [self.court, self.skate])
        page = self.client.get("/").content.decode()
        self.assertIn('id="shop_deals" data-scroller data-row-autoplay="5000">', page)
        self.assertIn('id="shop_new" data-scroller data-row-autoplay="5000">', page)
        # Product photos still move only by hand.
        self.assertIn('class="pcard__photo" data-loop="manual"', card(page, "shop_deals", self.court))


class NewArrivalsOfferTests(Case):
    def test_a_scheduled_new_arrivals_offer_starts_on_time_without_the_background_job(self):
        Product.objects.filter(pk=self.skate.pk).update(is_new_arrival=True)
        now = timezone.now()
        sale = Promotion.objects.create(name="New in", scope=Promotion.Scope.NEW, kind="percent", value=25,
                                        starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=3))
        self.client.get("/")
        self.assertIsNone(Product.objects.get(pk=self.skate.pk).discount_price)  # real prices until it starts
        Promotion.objects.filter(pk=sale.pk).update(starts_at=now - timedelta(seconds=1))  # its start time comes
        page = self.client.get("/").content.decode()
        sale.refresh_from_db()
        self.assertEqual(sale.status, "running")
        self.assertEqual(Product.objects.get(pk=self.skate.pk).discount_price, Decimal("2700"))  # 3,600 less 25%
        self.assertEqual(Product.objects.get(pk=self.court.pk).discount_price, None)  # not a New Arrival
        for row in ("shop_new", "shop_deals"):
            shown = card(page, row, self.skate)
            self.assertIn('<span class="pcard__flag pcard__flag--offer pcard__flag--save">Save ৳900</span>', shown)
            self.assertIn('<p class="pcard__price is-sale"><b class="pcard__now">৳2,700</b><span class="pcard__off">'
                          '<span class="sr-only">Regular price ৳3,600, </span>25% Off</span></p>', shown)
        self.assertIn(self.skate, self.client.get("/sale/").context["page"].object_list)
        # The same price in the bag and at checkout, and on the order.
        pair = self.variant(self.skate, 42, "Black")
        self.client.post(reverse("cart:add"), {"variant": pair.pk, "quantity": 1})
        self.assertEqual(self.client.get(reverse("cart:detail")).context["prices"]["goods"], Decimal("2700"))
        signed_in(self.client)
        self.assertEqual(self.client.get(reverse("orders:checkout")).context["prices"]["goods"], Decimal("2700"))
        signed_in(self.client)
        self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "2700"})
        self.assertEqual(OrderItem.objects.get().unit_price, Decimal("2700"))

    def test_staff_can_choose_new_arrivals_as_the_target(self):
        from apps.accounts.models import User
        self.client.force_login(User.objects.create_superuser("boss@example.com", "x"))
        page = self.client.get(reverse("dashboard:promotion_new")).content.decode()
        self.assertRegex(page, r'<input type="radio" name="scope" value="new"[^>]*>\s*New Arrivals')


class EUSizeTests(Case):
    def setUp(self):
        super().setUp()
        self.boot = self.shoe("Ankle Boot", "sneakers-classic-court-leather", 4000,
                              {(36, "Black"): 5, (37, "Black"): 2, (41, "Black"): 0, (44, "Black"): 1})

    def sizes(self, html):
        data = json.loads(re.search(r'data-variants="([^"]+)"', html).group(1).replace("&quot;", '"'))
        return {v["o"]["Size"]: v["stock"] for v in data}

    def test_the_range_is_37_to_44(self):
        self.assertEqual(EU_SIZES, ["37", "38", "39", "40", "41", "42", "43", "44"])
        self.assertEqual([name for name, _ in self.client.get("/").context["shop_sizes"]], EU_SIZES)

    def test_product_page_and_picker_offer_only_real_options_in_the_range(self):
        expected = {"37": 2, "41": 0, "44": 1}  # 41 sold out: shown, unavailable; 36 not offered
        self.assertEqual(self.sizes(self.client.get(self.boot.get_absolute_url()).content.decode()), expected)
        picker = self.client.get(reverse("catalog:size_picker", args=[self.boot.slug])).content.decode()
        self.assertEqual(self.sizes(picker), expected)
        self.assertNotIn("Also in stock", picker)

    def test_the_server_sells_37_but_not_36_or_a_sold_out_size(self):
        sold = lambda size: self.variant(self.boot, size, "Black")
        self.client.post(reverse("cart:add"), {"variant": sold(36).pk, "quantity": 1})
        self.client.post(reverse("cart:add"), {"variant": sold(41).pk, "quantity": 1})
        self.assertEqual(self.client.get(reverse("cart:detail")).context["prices"]["goods"], Decimal("0"))
        self.client.post(reverse("cart:add"), {"variant": sold(37).pk, "quantity": 1})
        self.assertEqual(self.client.get(reverse("cart:detail")).context["prices"]["goods"], Decimal("4000"))
        signed_in(self.client)
        self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "4000"})
        line = OrderItem.objects.get()
        self.assertIn("37", line.options)
        # A past order in a size no longer sold online keeps its size.
        line.options = "Size: 36, Colour: Black"
        line.save()
        line.refresh_from_db()
        self.assertEqual(line.options, "Size: 36, Colour: Black")
        self.assertContains(self.client.get(line.order.get_absolute_url()), "36")

    def test_catalogue_filter_lists_37_to_44_and_finds_a_stocked_37(self):
        response = self.client.get("/shop/sneakers/")
        self.assertEqual([s.name for s in response.context["all_sizes"]], EU_SIZES)
        page = response.content.decode()
        size = {s.name: s.pk for s in Size.objects.filter(name__in=EU_SIZES)}
        self.assertIn(f'name="size" value="{size["37"]}"><span>37</span>', page)  # stocked: can be chosen
        self.assertIn(f'name="size" value="{size["39"]}" disabled><span>39<span class="sr-only"> (none in stock)', page)
        self.assertEqual(self.found("/shop/sneakers/", size=size["37"]), {"Ankle Boot"})
        self.assertEqual(self.found("/shop/sneakers/", size=size["41"]), set())  # sold out in every 41
