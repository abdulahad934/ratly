"""Category and catalogue pages with the homepage card, the two-line offer price, and the result bar, price labels and
filters in use. Run with: python manage.py test tests.test_catalogue_page"""
import re

from apps.catalog.models import Size

from .test_sneakers_reviews_offers import SneakerCase


def card(page, product):
    return page.split(f'data-product="{product.pk}"')[1].split("</article>")[0]


class CatalogueCardTests(SneakerCase):
    def test_category_page_uses_the_homepage_card(self):
        self.court.discount_price = 2100
        self.court.save()
        page = self.client.get("/shop/sneakers/").content.decode()
        self.assertIn('class="st-grid shop-grid"', page)
        court = card(page, self.court)
        self.assertIn('class="pcard__photo" data-loop="manual"', court)
        self.assertIn('class="pcard__tools"', court)  # Wishlist, top right
        self.assertIn('class="pcard__chat" href="/product/classic-court-low/contact/"', court)  # Message, bottom right
        self.assertIn(f'data-pick="/product/{self.court.slug}/size/"', court)  # both buttons open the size picker
        self.assertIn(">Add to Cart<", court)
        self.assertIn('class="is-buy" data-do="buy"', court)
        self.assertNotIn("includes/card", page)

    def test_offer_price_and_saving_from_the_real_values(self):
        self.court.discount_price = 2100  # 4,200 -> 2,100
        self.court.save()
        self.skate.discount_price = 2400  # 3,600 -> 2,400: 33.3%, shown as 33% so the saving is never overstated
        self.skate.save()
        for url in ("/shop/sneakers/", "/sale/", "/search/?q=court"):
            page = self.client.get(url).content.decode()
            self.assertIn('<p class="pcard__price is-sale"><b class="pcard__now">৳2,100</b><span class="pcard__off">'
                          '<span class="sr-only">Regular price ৳4,200, </span>50% Off</span></p>', card(page, self.court))
        page = self.client.get("/shop/sneakers/").content.decode()
        self.assertIn("৳2,400</b>", card(page, self.skate))
        self.assertIn(">33% Off</span>", card(page, self.skate))
        # No sale: the standard price only, without the orange or a saving.
        self.assertIn('<p class="pcard__price"><b class="pcard__now">৳3,100</b></p>', card(page, self.old))

    def test_the_card_on_the_homepage_shows_the_same_price(self):
        self.skate.discount_price = 2700
        self.skate.is_new_arrival = True
        self.skate.save()
        page = self.client.get("/").content.decode()
        self.assertIn('<b class="pcard__now">৳2,700</b><span class="pcard__off"><span class="sr-only">Regular price '
                      '৳3,600, </span>25% Off</span>', card(page, self.skate))


class CatalogueLayoutTests(SneakerCase):
    def test_result_count_sort_and_price_labels(self):
        page = self.client.get("/shop/sneakers/").content.decode()
        self.assertIn('<p class="shopbar__count" aria-live="polite"><b>3</b> results</p>', page)
        self.assertIn('<label for="f-sort">Sort by</label><select id="f-sort" name="sort"', page)
        self.assertIn('<label for="f-min">Min price<input id="f-min"', page)
        self.assertIn('<label for="f-max">Max price<input id="f-max"', page)
        self.assertNotIn('class="chips"', page)  # nothing to clear

    def test_filters_in_use_each_removable_and_clear_all(self):
        size = Size.objects.get(name="42").pk
        response = self.client.get("/shop/sneakers/", {"sub": "sneakers-skate", "size": size, "stock": "1",
                                                       "min": "1000", "sort": "price", "page": "1"})
        chips = {f["label"]: f["url"] for f in response.context["active_filters"]}
        self.assertEqual(list(chips), ["In stock only", "Price: From ৳1,000", "EU 42"])
        self.assertNotIn("stock=", chips["In stock only"])
        self.assertIn(f"size={size}", chips["In stock only"])
        self.assertNotIn("min=", chips["Price: From ৳1,000"])
        self.assertNotIn("size=", chips["EU 42"])
        for url in chips.values():
            self.assertNotIn("page=", url)
            self.assertIn("sub=sneakers-skate", url)
        self.assertEqual(response.context["clear_url"], "/shop/sneakers/?sub=sneakers-skate&sort=price")
        page = response.content.decode()
        self.assertIn('<a class="chips__clear" href="/shop/sneakers/?sub=sneakers-skate&amp;sort=price">Clear all</a>',
                      page)
        # Clearing keeps the search words.
        self.assertEqual(self.client.get("/search/", {"q": "court", "stock": "1"}).context["clear_url"],
                         "/search/?q=court")

    def test_filtering_and_sorting_change_the_results(self):
        self.court.discount_price = 2100
        self.court.save()
        names = lambda **p: [x.name for x in self.client.get("/shop/sneakers/", p).context["page"]]
        self.assertEqual(names(sort="price"), ["Classic Court Low", "Men's Trainer", "Skate Sneaker"])  # by the sale price
        self.assertEqual(names(sort="-price"), ["Skate Sneaker", "Men's Trainer", "Classic Court Low"])
        self.assertEqual(names(sort="price", max="3200"), ["Classic Court Low", "Men's Trainer"])
        self.assertEqual(names(sort="price", min="3200"), ["Skate Sneaker"])
        self.assertEqual(names(sale="1"), ["Classic Court Low"])
        page = self.client.get("/shop/sneakers/", {"max": "3200"}).content.decode()
        self.assertIn("<b>2</b> results", page)
        self.assertEqual(re.findall(r"Price: Up to ৳3,200", page), ["Price: Up to ৳3,200"])
