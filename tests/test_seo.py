"""Search engines: editable page titles and descriptions, canonical links, robots.txt, sitemap.xml, product
structured data with the displayed BDT price and real stock, and keeping the Render trial preview out of Google.
Run with: python manage.py test tests.test_seo"""
import json
import re
from html import unescape
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Category, Collection, Inventory
from apps.core import seo
from apps.core.models import SeoPage
from apps.marketing.models import Promotion, PromotionItem

from .test_footwear import ShoeCase

LIVE = {"SITE_URL": "https://shop.example.com", "CUSTOM_DOMAINS": ["shop.example.com", "www.shop.example.com"],
        "ALLOWED_HOSTS": ["shop.example.com", "www.shop.example.com", "ratly-trial.onrender.com", "testserver"]}
ONRENDER = {"HTTP_HOST": "ratly-trial.onrender.com"}
OWN = {"HTTP_HOST": "shop.example.com"}


def schema(html):
    found = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    return json.loads(found.group(1)) if found else None


def title(html):
    return unescape(re.search(r"<title>(.*?)</title>", html, re.S).group(1).strip())


def description(html):
    return unescape(re.search(r'<meta name="description" content="([^"]*)"', html).group(1))


@override_settings(**LIVE)
class SeoCase(ShoeCase):
    def get(self, url, host=OWN, **params):
        return self.client.get(url, params, **host)

    def html(self, url, host=OWN, **params):
        response = self.get(url, host, **params)
        self.assertEqual(response.status_code, 200, url)
        return response.content.decode()


class EditableTitleTests(SeoCase):
    def test_fixed_pages_use_the_title_staff_wrote_and_fall_back_when_empty(self):
        before = self.html("/delivery/")
        page = SeoPage.objects.get(path="/delivery/")
        page.title, page.description = "Delivery across Bangladesh | RATLY", "Dhaka in 1-2 days, elsewhere in 3-5."
        page.save()  # the saved signal clears the cache, so the change shows at once
        html = self.html("/delivery/")
        self.assertEqual(title(html), "Delivery across Bangladesh | RATLY")
        self.assertEqual(description(html), "Dhaka in 1-2 days, elsewhere in 3-5.")
        page.title = page.description = ""
        page.save()
        self.assertEqual(title(self.html("/delivery/")), title(before))

    def test_seeded_page_titles_start_empty(self):
        self.assertTrue(SeoPage.objects.filter(path="/new-arrivals/").exists())
        self.assertFalse(SeoPage.objects.exclude(title="", description="").exists())

    def test_category_and_collection_search_text(self):
        men = Category.objects.get(slug="men")
        men.seo_title, men.seo_description = "Men's shoes in Bangladesh", "Sandals and more, delivered."
        men.save()
        html = self.html("/shop/men/")
        self.assertEqual(title(html), "Men's shoes in Bangladesh")
        self.assertEqual(description(html), "Sandals and more, delivered.")
        col = Collection.objects.create(name="Summer Picks", slug="summer-picks", description="Light pairs.")
        col.products.add(self.sandal)
        html = self.html(col.get_absolute_url())
        self.assertIn("Summer Picks", title(html))
        self.assertEqual(description(html), "Light pairs.")
        col.seo_title, col.seo_description = "Summer shoes | RATLY", "Our lightest pairs for the heat."
        col.save()
        html = self.html(col.get_absolute_url())
        self.assertEqual(title(html), "Summer shoes | RATLY")
        self.assertEqual(description(html), "Our lightest pairs for the heat.")

    def test_product_search_text(self):
        self.sandal.seo_title, self.sandal.seo_description = "Brown strap sandal", "Two straps, cushioned sole."
        self.sandal.save()
        html = self.html(self.sandal.get_absolute_url())
        self.assertIn("Brown strap sandal", title(html))
        self.assertIn("Two straps, cushioned sole.", html)

    def test_page_path_must_be_a_local_address(self):
        from django.core.exceptions import ValidationError
        for bad in ("https://other.example/", "about/", "//evil.example/"):
            with self.assertRaises(ValidationError, msg=bad):
                SeoPage(path=bad).full_clean()


class CanonicalTests(SeoCase):
    def canonical(self, html):
        found = re.findall(r'<link rel="canonical" href="([^"]+)"', html)
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def test_canonical_uses_the_own_domain_without_parameters(self):
        self.assertEqual(self.canonical(self.html("/")), "https://shop.example.com/")
        url = self.sandal.get_absolute_url()
        self.assertEqual(self.canonical(self.html(url, utm_source="fb")), f"https://shop.example.com{url}")
        self.assertEqual(self.canonical(self.html("/about/")), "https://shop.example.com/about/")
        self.assertEqual(self.canonical(self.html("/shop/men/")), "https://shop.example.com/shop/men/")
        # the www host still points Google at the address in SITE_URL
        self.assertEqual(self.canonical(self.html("/", {"HTTP_HOST": "www.shop.example.com"})), "https://shop.example.com/")

    def test_filtered_and_search_pages_have_no_canonical(self):
        self.assertIsNone(self.canonical(self.html("/shop/men/", size=42)))
        html = self.html("/search/", q="sandal")
        self.assertIsNone(self.canonical(html))
        self.assertIn('content="noindex', html)

    def test_private_pages_are_noindex(self):
        html = self.html(reverse("cart:detail"))
        self.assertIsNone(self.canonical(html))
        self.assertIn('<meta name="robots" content="noindex, nofollow">', html)


class PreviewTests(SeoCase):
    def test_onrender_host_is_never_indexed(self):
        response = self.get("/", ONRENDER)
        html = response.content.decode()
        self.assertEqual(response.headers["X-Robots-Tag"], "noindex, nofollow")
        self.assertIn('<meta name="robots" content="noindex, nofollow">', html)
        self.assertNotIn('rel="canonical"', html)
        self.assertEqual(self.get("/robots.txt", ONRENDER).content.decode(), "User-agent: *\nDisallow: /\n")
        self.assertEqual(self.get("/sitemap.xml", ONRENDER).status_code, 404)

    def test_preview_mode_keeps_even_the_own_domain_out(self):
        with self.settings(PREVIEW_MODE=True):
            response = self.get("/")
            self.assertIn("noindex", response.headers["X-Robots-Tag"])
            self.assertNotIn('rel="canonical"', response.content.decode())
            self.assertEqual(self.get("/robots.txt").content.decode(), "User-agent: *\nDisallow: /\n")
            self.assertEqual(self.get("/sitemap.xml").status_code, 404)

    def test_own_domain_has_no_noindex(self):
        response = self.get("/")
        self.assertNotIn("X-Robots-Tag", response.headers)
        self.assertNotIn('name="robots"', response.content.decode())

    def test_onrender_as_site_url_is_still_not_indexed(self):
        with self.settings(SITE_URL="https://ratly-trial.onrender.com", CUSTOM_DOMAINS=[]):
            self.assertFalse(seo.indexable_host("ratly-trial.onrender.com"))
            self.assertEqual(self.get("/robots.txt", ONRENDER).content.decode(), "User-agent: *\nDisallow: /\n")


class RobotsAndSitemapTests(SeoCase):
    def test_robots_closes_private_areas_and_names_the_sitemap(self):
        text = self.get("/robots.txt").content.decode()
        for path in ("/dashboard/", "/admin/", "/account/", "/order/", "/cart/", "/checkout/", "/payments/", "/search/"):
            self.assertIn(f"Disallow: {path}\n", text)
        self.assertNotIn("Disallow: /\n", text)
        self.assertIn("Sitemap: https://shop.example.com/sitemap.xml", text)

    def test_sitemap_lists_published_pages_on_the_own_domain(self):
        col = Collection.objects.create(name="Summer Picks", slug="summer-picks")
        col.products.add(self.sandal)
        Collection.objects.create(name="Empty", slug="empty")
        hidden = self.shoe("Draft Shoe", "men-open-toe-sandals", 1000, {(42, "Brown"): 2}, status="draft")
        xml = self.get("/sitemap.xml", {"HTTP_HOST": "www.shop.example.com"}).content.decode()
        locs = set(re.findall(r"<loc>([^<]+)</loc>", xml))
        base = "https://shop.example.com"
        for url in ("/", "/new-arrivals/", "/about/", "/delivery/", self.sandal.get_absolute_url(),
                    self.pump.get_absolute_url(), "/shop/men/", "/shop/women/", col.get_absolute_url()):
            self.assertIn(base + url, locs)
        self.assertNotIn(base + hidden.get_absolute_url(), locs)
        self.assertNotIn(base + "/collections/empty/", locs)
        self.assertTrue(all(loc.startswith(base + "/") for loc in locs))
        self.assertFalse(any(p in loc for loc in locs for p in seo.PRIVATE))


class ProductDataTests(SeoCase):
    def data(self, product):
        found = schema(self.html(product.get_absolute_url()))
        self.assertIsNotNone(found)
        return found

    def test_price_is_the_displayed_bdt_price_and_stock_is_real(self):
        data = self.data(self.sandal)
        self.assertEqual(data["@type"], "Product")
        self.assertEqual(data["sku"], self.sandal.sku)
        self.assertEqual(data["offers"]["priceCurrency"], "BDT")
        self.assertEqual(data["offers"]["price"], "2450.00")
        self.assertEqual(data["offers"]["availability"], "https://schema.org/InStock")
        self.assertEqual(data["url"], f"https://shop.example.com{self.sandal.get_absolute_url()}")
        self.assertNotIn("priceValidUntil", data["offers"])
        self.assertNotIn("aggregateRating", data)

    def test_offer_price_and_end_date_while_a_sale_runs(self):
        ends = timezone.now() + timedelta(days=10)
        sale = Promotion.objects.create(name="Test sale", value=10, starts_at=timezone.now() - timedelta(days=1),
                                        ends_at=ends)
        Promotion.objects.filter(pk=sale.pk).update(status=Promotion.Status.RUNNING)
        type(self.sandal).objects.filter(pk=self.sandal.pk).update(discount_price=2205)
        PromotionItem.objects.create(promotion=sale, product=self.sandal, applied_price=2205)
        self.sandal.refresh_from_db()
        html = self.html(self.sandal.get_absolute_url())
        self.assertIn("2,205", html)  # the price the shopper sees
        data = schema(html)
        self.assertEqual(data["offers"]["price"], "2205.00")
        self.assertEqual(data["offers"]["priceValidUntil"], timezone.localtime(ends).date().isoformat())

    def test_staff_discount_without_a_sale_has_no_end_date(self):
        type(self.pump).objects.filter(pk=self.pump.pk).update(discount_price=2950)
        self.pump.refresh_from_db()
        data = self.data(self.pump)
        self.assertEqual(data["offers"]["price"], "2950.00")
        self.assertNotIn("priceValidUntil", data["offers"])

    def test_sold_out_product_is_out_of_stock(self):
        Inventory.objects.filter(variant__product=self.pump).update(quantity=0)
        self.assertEqual(self.data(self.pump)["offers"]["availability"], "https://schema.org/OutOfStock")

    def test_rating_only_from_real_reviews(self):
        self.assertNotIn("aggregateRating", seo.product_data(self.sandal, {"average": None, "count": 0}))
        rating = seo.product_data(self.sandal, {"average": 4.5, "count": 2})["aggregateRating"]
        self.assertEqual((rating["ratingValue"], rating["reviewCount"]), ("4.5", 2))

    def test_text_cannot_break_out_of_the_script(self):
        self.sandal.name = 'Sandal </script><script>alert(1)</script>'
        self.sandal.save()
        html = self.html(self.sandal.get_absolute_url())
        block = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
        self.assertNotIn("<", block)
        self.assertEqual(json.loads(block)["name"], self.sandal.name)


class DashboardTests(SeoCase):
    def staff(self, *perms):
        user = get_user_model().objects.create_user(email=f"seo{len(perms)}@example.com", password="pw-12345-long",
                                                    is_staff=True)
        for perm in perms:
            app, code = perm.split(".")
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=code))
        self.client.force_login(user)
        return user

    def test_staff_with_the_permission_edit_page_titles(self):
        self.staff("core.view_seopage", "core.change_seopage", "catalog.view_product")
        page = SeoPage.objects.get(path="/sale/")
        self.assertEqual(self.client.get(reverse("dashboard:crud", args=["seo-pages"])).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard:seo")), "Page titles")
        url = reverse("dashboard:crud_edit", args=["seo-pages", page.pk])
        response = self.client.post(url, {"name": page.name, "path": "/sale/", "title": "Shoe sale | RATLY",
                                          "description": "Every pair on offer this week."})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(title(self.html("/sale/")), "Shoe sale | RATLY")

    def test_staff_without_the_permission_are_refused(self):
        self.staff("catalog.view_product")
        self.assertIn(self.client.get(reverse("dashboard:crud", args=["seo-pages"])).status_code, (302, 403))
        page = SeoPage.objects.get(path="/sale/")
        self.client.post(reverse("dashboard:crud_edit", args=["seo-pages", page.pk]),
                         {"name": "x", "path": "/sale/", "title": "Hacked", "description": ""})
        page.refresh_from_db()
        self.assertEqual(page.title, "")

    def test_roles_that_edit_pages_may_edit_page_titles(self):
        from django.contrib.auth.models import Group
        for group in Group.objects.filter(permissions__codename="change_page"):
            self.assertTrue(group.permissions.filter(codename="change_seopage").exists(), group.name)

    def test_category_form_has_search_fields(self):
        self.client.force_login(get_user_model().objects.create_superuser(email="root@example.com", password="pw-12345-long"))
        men = Category.objects.get(slug="men")
        html = self.client.get(reverse("dashboard:crud_edit", args=["categories", men.pk])).content.decode()
        self.assertIn('name="seo_title"', html)
        self.assertIn('name="seo_description"', html)
