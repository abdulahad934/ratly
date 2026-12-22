"""The homepage hero campaigns: the setup command, the separate product picture, the dashboard form and the links.
Run with: python manage.py test tests.test_hero_campaigns"""
import io
import shutil
import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.core.models import Banner

MEDIA = tempfile.mkdtemp(prefix="hero-tests-")  # never the real media folder


def setup(*args):
    out = io.StringIO()
    call_command("hero_campaigns", *args, stdout=out)
    return out.getvalue()


def png():
    buf = io.BytesIO()
    Image.new("RGBA", (80, 40), (120, 60, 20, 0)).save(buf, "PNG")
    return SimpleUploadedFile("shoe.png", buf.getvalue(), "image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class HeroCampaignTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        Banner.objects.all().delete()  # test database only

    def test_dry_run_writes_nothing(self):
        self.assertIn("new banner", setup())
        self.assertFalse(Banner.objects.exists())

    def test_setup_reuses_matching_banners_and_can_run_again(self):
        men = Banner.objects.create(title="Old men", link="/shop/men/", image="banners/x.webp", order=3)
        other = Banner.objects.create(title="Every shoe", link="/shop/footwear/", image="banners/y.webp")
        setup("--apply")
        self.assertEqual(Banner.objects.count(), 5)  # Sneakers, Men, Women, Sandals and the switched-off one
        men.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((men.title, men.order, men.is_active), ("Men\u2019s Shoes", 1, True))
        self.assertFalse(other.is_active)  # switched off, not deleted
        self.assertEqual(list(Banner.objects.live().values_list("link", flat=True)),
                         ["/shop/sneakers/", "/shop/men/", "/shop/women/", "/shop/footwear/?style=sandals"])
        # The owner's later changes survive another run, also a new link.
        Banner.objects.filter(pk=men.pk).update(title="Eid shoes", link="/sale/")
        Banner.objects.filter(pk=other.pk).update(is_active=True)
        self.assertIn("unchanged: Eid shoes", setup("--apply"))
        self.assertEqual(Banner.objects.count(), 5)
        self.assertEqual(Banner.objects.live().count(), 5)

    def test_homepage_shows_the_campaigns_in_separate_layers(self):
        setup("--apply")
        page = self.client.get("/").content.decode()
        hero = page[page.index("data-hero-slider"):page.index("</section>", page.index("data-hero-slider"))]
        self.assertLess(page.index("data-hero-slider"), page.index("mk-footer"))
        # Sneakers is one photo with a phone version; the other three have a cut-out shoe on a background.
        self.assertEqual((hero.count('class="hs-scene__photo"'), hero.count('class="hs-product"')), (4, 3))
        for link, label in (("/shop/sneakers/", "Shop Sneakers"), ("/shop/men/", "Shop Men"), ("/shop/women/", "Shop Women"),
                            ("/shop/footwear/?style=sandals", "Shop Sandals")):
            self.assertIn(f'href="{link}" draggable="false">{label}<', hero)
        self.assertIn("hs-slide--dark hs-slide--a is-current", hero)  # Sneakers first
        self.assertIn('<span class="hs-tab__short">Sandals</span>', hero)
        self.assertIn("js/hero-slider", page)
        self.assertNotIn("js/hero-slider", self.client.get("/about/").content.decode())

    def test_the_dashboard_edits_every_part_of_a_campaign(self):
        setup("--apply")
        banner = Banner.objects.get(setup_key="women")
        old = banner.product_image.name
        self.client.force_login(User.objects.create_superuser("+8801700000009", "pass-word-123"))
        url = reverse("dashboard:crud_edit", args=["banners", banner.pk])
        form = self.client.get(url)
        for field in ("image", "product_image", "title", "subtitle", "button_text", "link", "order", "is_active",
                      "starts_at", "ends_at"):
            self.assertContains(form, f'name="{field}"')
        self.assertNotContains(form, "setup_key")
        response = self.client.post(url, {
            "placement": "hero", "title": "Party heels", "subtitle": "New in", "button_text": "See heels",
            "link": "/shop/women/?style=heels", "text_tone": "dark", "tab_label": "Heels", "eyebrow": "", "order": 1,
            "starts_at": "", "ends_at": "", "is_active": "on", "product_image": png()})
        self.assertEqual(response.status_code, 302)
        banner.refresh_from_db()
        self.assertNotEqual(banner.product_image.name, old)
        with banner.product_image.open() as f:
            self.assertIn("A", Image.open(f).getbands())  # still transparent
        self.client.logout()
        self.assertContains(self.client.get("/"), "<h2>Party heels</h2>")
