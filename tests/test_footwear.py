"""The footwear store: the conversion command, filters that match one in-stock pair, sizes enforced on the server,
size guides, homepage rows, the review list, the import with options, and the size, colour and restock reports.
Run with: python manage.py test tests.test_footwear"""
import io

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.cart.models import CartItem
from apps.catalog.models import (Brand, Category, Collection, Color, Inventory, Product, ProductVariant, Review, Size,
                                 SizeChart)
from apps.core.models import Banner, SiteSettings
from apps.core.site import clear as clear_site_cache, load_settings
from apps.marketplace import menu
from apps.orders.models import Order, OrderItem
from tests.buying import buy
from tests.layout import switch_on
from .shopper import signed_in


def convert(*args):
    out = io.StringIO()
    call_command("footwear_store", *args, stdout=out)
    return out.getvalue()


class ConversionTests(TestCase):
    """The command on a shop that still sells gadgets and bags."""

    def setUp(self):
        self.footwear = Category.objects.create(name="Shoes & Footwear", slug="footwear")
        trainers = Category.objects.create(name="Trainers", slug="trainers", parent=self.footwear)
        self.bags = Category.objects.create(name="Bags", slug="accessories")
        self.runner = Product.objects.create(name="Mesh Runner", sku="DEMO-047", category=trainers, price=3850)
        self.mystery = Product.objects.create(name="Unknown Shoe", sku="X-1", category=trainers, price=100)
        self.bag = Product.objects.create(name="Satchel", sku="DEMO-049", category=self.bags, price=6850)
        self.variant = ProductVariant.objects.create(product=self.bag)
        self.order = Order.objects.create(full_name="Rina", phone="+8801712345678", address="1 Road", area="Banani",
                                          district="Dhaka", subtotal=6850, delivery_charge=80, total=6930)
        self.line = OrderItem.objects.create(order=self.order, product=self.bag, variant=self.variant, name="Satchel",
                                             sku="DEMO-049", unit_price=6850, quantity=1)
        Banner.objects.create(placement="hero", title="Bags", link="/shop/accessories/", image="banners/x.webp")
        Banner.objects.create(placement="hero", title="Shoes", link="/shop/footwear/", image="banners/y.webp")

    def test_dry_run_changes_nothing(self):
        self.assertIn("Nothing was changed", convert())
        self.assertFalse(Category.objects.filter(slug="men").exists())
        self.bag.refresh_from_db()
        self.assertEqual(self.bag.status, "active")

    def test_apply_moves_shoes_and_hides_the_rest_without_deleting(self):
        before = (Product.objects.count(), Order.objects.count(), Banner.objects.count())
        output = convert("--apply")
        self.assertEqual((Product.objects.count(), Order.objects.count(), Banner.objects.count()), before)
        self.runner.refresh_from_db()
        self.assertEqual(self.runner.category.slug, "men-running-sports-shoes")
        self.assertEqual((self.runner.upper_material, self.runner.unit, self.runner.slug), ("mesh", "pair", "mesh-runner"))
        self.assertIn("choose its category in the dashboard: Unknown Shoe", output)
        self.bag.refresh_from_db()
        self.line.refresh_from_db()
        self.assertEqual((self.bag.status, self.line.product, self.line.variant), ("archived", self.bag, self.variant))
        self.assertEqual(list(Banner.objects.filter(is_active=True).values_list("title", flat=True)), ["Shoes"])
        self.assertEqual(Category.objects.filter(parent__slug="women").count(), 20)
        self.assertEqual(self.client.get("/shop/accessories/").status_code, 404)
        self.assertEqual(self.client.get(self.bag.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.client.get("/search/?q=satchel"), self.bag.get_absolute_url())

    def test_running_again_keeps_the_owners_changes(self):
        convert("--apply")
        Category.objects.filter(slug="men-loafers").update(name="Penny Loafers", is_active=False)
        Product.objects.filter(pk=self.bag.pk).update(status="active")
        self.assertIn("0 change(s) made", convert("--apply"))
        self.assertTrue(Category.objects.filter(slug="men-loafers", name="Penny Loafers", is_active=False).exists())

    def test_the_old_reshape_command_refuses_to_run(self):
        convert("--apply")
        with self.assertRaisesMessage(CommandError, "footwear store"):
            call_command("reshape_catalogue", "--apply", stdout=io.StringIO())


class ShoeCase(TestCase):
    def setUp(self):
        cache.clear()
        convert("--apply")
        clear_site_cache()
        menu.clear()
        self.brown = Color.objects.create(name="Brown", hex_code="#7a4a2a")
        self.black = Color.objects.create(name="Black", hex_code="#111111")
        self.sandal = self.shoe("Two-Strap Sandal", "men-open-toe-sandals", 2450,
                                {(42, "Brown"): 5, (43, "Brown"): 0, (43, "Black"): 4})
        self.pump = self.shoe("Plain Pump", "women-pumps", 3950, {(37, "Black"): 3, (38, "Black"): 0})

    def shoe(self, name, category, price, options, **extra):
        product = Product.objects.create(name=name, sku=name.upper().replace(" ", "-"), price=price, unit="pair",
                                         category=Category.objects.get(slug=category), **extra)
        for (size, colour), stock in options.items():
            variant = ProductVariant.objects.create(
                product=product, size=Size.objects.get(name=str(size)) if size else None,
                color=Color.objects.get(name=colour) if colour else None)
            Inventory.objects.update_or_create(variant=variant, defaults={"quantity": stock})
        return product

    def variant(self, product, size, colour):
        return product.variants.get(size__name=str(size), color__name=colour)

    def found(self, url, **params):
        return {p.name for p in self.client.get(url, params).context["page"]}

    def order(self, variant, quantity=1, status="delivered", **extra):
        order = Order.objects.create(full_name="Rina", phone="+8801712345678", address="1 Road", area="Banani",
                                     district="Dhaka", subtotal=100, delivery_charge=0, total=100, status=status, **extra)
        OrderItem.objects.create(order=order, product=variant.product, variant=variant, name=variant.product.name,
                                 sku=variant.sku, options=variant.label, unit_price=variant.product.price, quantity=quantity)
        return order


class ListingTests(ShoeCase):
    def size(self, name):
        return Size.objects.get(name=str(name)).pk

    def test_size_and_colour_must_match_the_same_available_pair(self):
        url = "/shop/men/"
        self.assertEqual(self.found(url, size=self.size(42), color=self.brown.pk), {"Two-Strap Sandal"})
        self.assertEqual(self.found(url, size=self.size(43), color=self.black.pk), {"Two-Strap Sandal"})
        self.assertEqual(self.found(url, size=self.size(42), color=self.black.pk), set())   # no such pair
        self.assertEqual(self.found(url, size=self.size(43), color=self.brown.pk), set())   # exists, but sold out
        self.assertEqual(self.found("/shop/women/", size=self.size(38)), set())

    def test_brand_style_material_price_offer_and_rating_filters(self):
        brand = Brand.objects.create(name="Example Brand")
        Product.objects.filter(pk=self.sandal.pk).update(brand=brand, upper_material="leather")
        Product.objects.filter(pk=self.pump.pk).update(discount_price=2950)
        every = "/shop/footwear/"
        self.assertEqual(self.found(every), {"Two-Strap Sandal", "Plain Pump"})
        self.assertEqual(self.found(every, style="sandals"), {"Two-Strap Sandal"})
        self.assertEqual(self.found(every, brand=brand.pk), {"Two-Strap Sandal"})
        self.assertEqual(self.found(every, material="leather"), {"Two-Strap Sandal"})
        self.assertEqual(self.found(every, sale=1), {"Plain Pump"})
        self.assertEqual(self.found(every, cat="women"), {"Plain Pump"})
        self.assertEqual(self.found(every, max=2500), {"Two-Strap Sandal"})
        self.assertNotIn("rating", dict(self.client.get(every).context["sorts"]))
        user = User.objects.create_user("r@example.com", "x")
        Review.objects.create(product=self.pump, user=user, rating=5, body="Good", is_approved=True)
        self.assertNotIn("rating", dict(self.client.get(every).context["sorts"]))  # no purchase behind it
        buy(user, self.pump)
        self.assertEqual(self.found(every, rating=4), {"Plain Pump"})
        page = self.client.get(every, {"sort": "discount"})
        self.assertEqual([p.name for p in page.context["page"]], ["Plain Pump", "Two-Strap Sandal"])
        self.assertIn("rating", dict(page.context["sorts"]))

    def test_unknown_filter_values_do_not_break_the_page(self):
        response = self.client.get("/shop/men/?size=abc&color=-1&brand=x&material=gold&style=nope&rating=9&sort=zzz&min=a")
        self.assertEqual(response.status_code, 200)

    def test_only_populated_categories_reach_the_shop(self):
        html = self.client.get("/").content.decode()
        self.assertIn("/shop/men/?sub=men-open-toe-sandals", html)
        self.assertNotIn("men-loafers", html)
        self.assertNotIn('href="/shop/kids/"', html)
        self.assertEqual([c["name"] for c in menu.category_menu()["collections"]], ["Men's Open-Toe Sandals"])
        self.assertContains(self.client.get("/collections/mens-open-toe-sandals/"), "Two-Strap Sandal")

    def test_old_footwear_links_still_work(self):
        self.assertRedirects(self.client.get("/shop/footwear/?sub=heels"), "/shop/footwear/?style=heels")
        self.assertContains(self.client.get("/shop/footwear/?style=heels"), "<h1>Heels")
        self.assertEqual(self.client.get("/shop/footwear/").status_code, 200)

    def test_search_knows_departments_and_plurals(self):
        self.assertEqual(self.found("/search/", q="men sandals"), {"Two-Strap Sandal"})
        self.assertEqual(self.found("/search/", q="women's shoes"), {"Plain Pump"})
        self.assertEqual(self.found("/search/", q="men"), {"Two-Strap Sandal"})
        self.assertEqual(self.found("/search/", q="heels"), {"Plain Pump"})


class BuyingTests(ShoeCase):
    CHECKOUT = {"full_name": "Test Buyer", "phone": "01712345678", "address": "1 Test Road", "area": "Banani",
                "district": "Dhaka", "payment_method": "cod"}

    def add(self, variant, **extra):
        return self.client.post(reverse("cart:add"), {"variant": variant.pk, "quantity": 1, **extra})

    def test_a_pair_can_be_ordered_and_only_its_own_stock_goes_down(self):
        chosen = self.variant(self.sandal, 42, "Brown")
        self.add(chosen)
        signed_in(self.client)
        self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "2450"})
        line = OrderItem.objects.get()
        self.assertEqual((line.variant, line.options), (chosen, "Brown / 42"))
        self.assertEqual(Inventory.objects.get(variant=chosen).quantity, 4)
        self.assertEqual(Inventory.objects.get(variant=self.variant(self.sandal, 43, "Black")).quantity, 4)

    def test_sold_out_and_unsized_options_are_refused(self):
        self.add(self.variant(self.sandal, 43, "Brown"))
        unsized = ProductVariant.objects.create(product=self.sandal, color=self.brown)
        Inventory.objects.update_or_create(variant=unsized, defaults={"quantity": 9})
        response = self.client.post(reverse("cart:add"), {"variant": unsized.pk, "quantity": 1}, follow=True)
        self.assertContains(response, "Please choose a size.")
        self.client.post(reverse("cart:add"), {"variant": "", "quantity": 1})
        self.assertFalse(CartItem.objects.exists())

    def test_checkout_refuses_a_pair_that_sold_out_or_lost_its_size(self):
        chosen = self.variant(self.sandal, 42, "Brown")
        for change in ("stock", "size"):
            with self.subTest(change):
                CartItem.objects.all().delete()
                self.add(chosen)
                self.assertTrue(CartItem.objects.exists())
                if change == "stock":
                    Inventory.objects.filter(variant=chosen).update(quantity=0)
                else:
                    ProductVariant.objects.filter(pk=chosen.pk).update(size=None)
                signed_in(self.client)
                self.client.post(reverse("orders:checkout"), {**self.CHECKOUT, "expected_goods": "2450"})
                self.assertFalse(Order.objects.exists())
                Inventory.objects.filter(variant=chosen).update(quantity=5)

    def test_product_page_offers_sizes_and_the_supplied_guide_only(self):
        url = self.sandal.get_absolute_url()
        page = self.client.get(url)
        self.assertContains(page, "Size (EU)")
        self.assertContains(page, "has not been confirmed yet")
        self.assertNotContains(page, "Foot length (cm)")
        brand = Brand.objects.create(name="Example Brand")
        SizeChart.objects.create(name="Men", brand=brand, rows=[["42", "8", "26.5"]])
        self.sandal.brand = brand
        self.sandal.save()
        page = self.client.get(url)
        self.assertContains(page, "Foot length (cm)")
        self.assertContains(page, "<td>26.5</td>")
        own = SizeChart.objects.create(name="This model", rows=[["42", "", "27.1"]])
        self.sandal.size_chart = own
        self.sandal.save()
        page = self.client.get(url)
        self.assertContains(page, "<td>27.1</td>")
        self.assertNotContains(page, "UK size")  # none was supplied, so no empty column

    def test_card_never_adds_a_shoe_without_asking_for_the_size(self):
        one = self.shoe("One Size Left", "men-slides", 900, {(44, "Black"): 2})
        html = self.client.get("/shop/men/?sub=men-slides").content.decode()
        self.assertNotIn(f'name="variant" value="{one.single_variant.pk}"', html)
        self.assertIn(f'data-pick="{reverse("catalog:size_picker", args=[one.slug])}"', html)  # the size picker


class HomepageRowTests(ShoeCase):
    def setUp(self):
        super().setUp()
        switch_on("shop_best", "shop_trending", "shop_men", "shop_sandals", "shop_formal", "shop_recommended")

    def rows(self):
        return self.client.get("/").context["shoes"]

    def test_best_sellers_and_trending_need_real_orders(self):
        Product.objects.update(is_bestseller=True)
        rows = self.rows()
        self.assertNotIn("shop_best", rows)
        self.assertNotIn("shop_trending", rows)
        self.order(self.variant(self.pump, 37, "Black"), status="cancelled")
        self.assertNotIn("shop_best", self.rows())
        self.order(self.variant(self.pump, 37, "Black"), 2)
        rows = self.rows()
        self.assertEqual([p.name for p in rows["shop_best"]["products"]], ["Plain Pump"])
        self.assertEqual([p.name for p in rows["shop_trending"]["products"]], ["Plain Pump"])
        self.assertEqual(self.found("/best-sellers/"), {"Plain Pump"})

    def test_rows_hold_the_right_shoes_and_empty_rows_are_left_out(self):
        rows = self.rows()
        self.assertEqual([p.name for p in rows["shop_men"]["products"]], ["Two-Strap Sandal"])
        self.assertEqual([p.name for p in rows["shop_sandals"]["products"]], ["Two-Strap Sandal"])
        self.assertNotIn("shop_formal", rows)
        self.assertNotIn("shop_deals", rows)
        self.client.get(self.pump.get_absolute_url())
        self.shoe("Second Pump", "women-pumps", 100, {(37, "Black"): 1})
        row = self.rows()["shop_recommended"]
        self.assertEqual((row["title"], [p.name for p in row["products"]]), ("Recommended for you", ["Second Pump"]))


class StaffTests(ShoeCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("admin@example.com", "x")
        self.client.force_login(self.admin)

    def manager(self):
        from django.contrib.auth.models import Group
        user = User.objects.create_user("manager@example.com", "x", is_staff=True)
        user.groups.add(Group.objects.get(name="Product Manager"))
        return user

    def test_needs_review_lists_what_is_missing(self):
        page = self.client.get(reverse("dashboard:needs_review"))
        self.assertContains(page, "No photos")
        self.assertContains(page, "No size guide from the supplier")
        self.assertContains(page, "Out of stock: Brown / 43")
        self.assertContains(page, "No cost price")
        self.client.force_login(self.manager())
        page = self.client.get(reverse("dashboard:needs_review"))
        self.assertContains(page, "No photos")
        self.assertNotContains(page, "No cost price")

    def test_cost_price_is_hidden_from_staff_without_finance_access(self):
        Product.objects.filter(pk=self.sandal.pk).update(cost_price="1234.56")
        self.client.force_login(self.manager())
        for url in (reverse("dashboard:product", args=[self.sandal.pk]),
                    reverse("admin:catalog_product_change", args=[self.sandal.pk])):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "1234.56")
            self.assertNotContains(page, 'name="cost_price"')

    def test_size_guide_is_typed_as_lines_and_checked(self):
        url = reverse("dashboard:crud_new", args=["size-guides"])
        data = {"name": "Chart", "order": 0, "is_active": "on", "sizes": "41, 7.5, 26\n42, , 26.5"}
        self.client.post(url, data)
        self.assertEqual(SizeChart.objects.get(name="Chart").rows, [["41", "7.5", "26"], ["42", "", "26.5"]])
        bad = self.client.post(url, {**data, "name": "Bad", "sizes": "42, 8, 260"})
        self.assertContains(bad, "is not a possible foot length")
        self.assertFalse(SizeChart.objects.filter(name="Bad").exists())

    def test_a_shoe_goes_on_sale_only_with_sizes(self):
        data = {"name": "New Shoe", "sku": "NEW-1", "category": Category.objects.get(slug="men-sneakers").pk,
                "price": "1000", "status": "active", "new_stock": "2", "closure": "lace", "made_in": "CN"}
        url = reverse("dashboard:product_new")
        self.assertContains(self.client.post(url, data), "Tick the sizes you have")
        self.client.post(url, {**data, "sizes": [Size.objects.get(name="42").pk]})
        shoe = Product.objects.get(sku="NEW-1")
        self.assertEqual((shoe.closure, shoe.made_in, shoe.stock), ("lace", "CN", 2))

    def test_import_creates_every_size_and_colour_with_its_own_stock(self):
        from apps.dashboard.views.catalog import import_products
        Brand.objects.create(name="Example Brand")
        text = ("sku,name,category,price,status,brand,upper_material,sole,made_in,options\n"
                "IMP-1,Imported,Men / Open-Toe Sandals,1200,active,example brand,Genuine leather,Rubber,China,"
                "Brown/41=3|Brown/42=0|Black/42=7\n")
        self.assertTrue(import_products(text, self.admin)["saved"])
        shoe = Product.objects.get(sku="IMP-1")
        self.assertEqual({v.label: v.stock for v in shoe.variants.all()},
                         {"Brown / 41": 3, "Brown / 42": 0, "Black / 42": 7})
        self.assertEqual((shoe.upper_material, shoe.sole_material, shoe.made_in, shoe.unit),
                         ("leather", "rubber", "CN", "pair"))
        for options, problem in (("Brown/99=1", "not in the Sizes list"), ("Pink/42=1", "not in the Colours list"),
                                 ("Brown/42", "must look like"), ("", "needs its sizes")):
            row = text.replace("IMP-1", "IMP-2").replace("Brown/41=3|Brown/42=0|Black/42=7", options)
            report = import_products(row, self.admin)
            self.assertIn(problem, report["errors"][0][1])
        self.assertFalse(Product.objects.filter(sku="IMP-2").exists())

    def test_two_options_cannot_share_a_sku(self):
        first, second = self.sandal.variants.all()[:2]
        ProductVariant.objects.filter(pk=first.pk).update(own_sku="PAIR-1")
        url = reverse("dashboard:product_variants", args=[self.pump.pk])
        formset = self.client.get(url).context["formset"]
        data = {"v-TOTAL_FORMS": len(formset.forms), "v-INITIAL_FORMS": 2, "v-MIN_NUM_FORMS": 0, "v-MAX_NUM_FORMS": 300}
        for i, v in enumerate(self.pump.variants.all()):
            data |= {f"v-{i}-id": v.pk, f"v-{i}-size": v.size_id, f"v-{i}-color": v.color_id, f"v-{i}-own_sku": "pair-1"}
        self.assertContains(self.client.post(url, data), "already uses this SKU")

    def test_reports_count_real_sales_by_size_colour_collection_and_restock(self):
        from django.utils import timezone
        from apps.dashboard import reports
        self.order(self.variant(self.sandal, 42, "Brown"), 3)
        self.order(self.variant(self.sandal, 43, "Black"), 9, status="cancelled")
        today = timezone.localdate()
        self.assertEqual([r[:3] for r in reports.report_sizes(today, today, {})["rows"]], [["42", 1, 3]])
        self.assertEqual([r[:3] for r in reports.report_colours(today, today, {})["rows"]], [["Brown", 1, 3]])
        self.assertEqual(reports.report_collections(today, today, {})["rows"][0][:4], ["Men's Open-Toe Sandals", 1, 1, 3])
        restock = {r[2]: r[6] for r in reports.report_restock(today, today, {})["rows"]}
        self.assertEqual(restock["Brown / 42"], 1)           # 5 left, 3 sold today
        self.assertEqual(restock["Brown / 43"], "No sales yet")
        for name in ("sizes", "colours", "collections", "restock"):
            self.assertEqual(self.client.get(reverse("dashboard:reports"), {"report": name}).status_code, 200)

    def test_homepage_builder_hides_gadget_rows_until_used(self):
        url = reverse("dashboard:homepage")
        self.assertNotContains(self.client.get(url), 'value="market_audio"')
        site = load_settings()
        site.home_sections = [{"key": "shop_hero", "on": True}, {"key": "market_audio", "on": True}]
        site.save()
        self.assertContains(self.client.get(url), 'value="market_audio"')
        self.assertTrue(SiteSettings.objects.exists())

    def test_collection_by_category_follows_new_products(self):
        col = Collection.objects.get(slug="mens-open-toe-sandals")
        before = col.visible_products().count()
        self.shoe("Another Sandal", "men-open-toe-sandals", 500, {(42, "Black"): 1})
        self.assertEqual(col.visible_products().count(), before + 1)
