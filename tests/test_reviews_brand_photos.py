"""The store name from Settings, reviews tied to genuine purchases, and the photo popup in messages.
Run with: python manage.py test tests.test_reviews_brand_photos"""
from importlib import import_module

from django.apps import apps
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from apps.accounts.models import User
from apps.catalog.models import Product, ProductVariant, Review
from apps.core.site import load_settings
from apps.marketplace.models import Conversation
from apps.orders.models import Order

from .buying import buy
from .test_marketplace import photo
from .test_message_actions import FETCH, ActionCase
from .test_store import StoreTestCase


class ReviewTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.other = Product.objects.create(name="Plain Pump", sku="T-2", category=self.women, price=900)
        ProductVariant.objects.create(product=self.other, size=self.size, color=self.color)
        self.rima, self.nadia, self.karim = (
            User.objects.create_user(f"{n}@example.com", "x", first_name=n.title()) for n in ("rima", "nadia", "karim"))

    def review(self, user, rating, product=None, approved=True, body="Nice"):
        return Review.objects.create(product=product or self.product, user=user, rating=rating, body=body,
                                     is_approved=approved)

    def card(self, product=None):
        return Product.objects.for_cards().get(pk=(product or self.product).pk)

    def test_only_approved_reviews_with_a_completed_purchase_count(self):
        buy(self.rima, self.product)
        buy(self.nadia, self.product)
        self.review(self.rima, 5)
        self.review(self.nadia, 4)
        self.review(self.karim, 1, body="Never bought it")                    # approved by mistake, no purchase
        self.review(self.rima, 2, self.other)                                 # bought another product only
        card = self.card()
        self.assertEqual((card.review_count, float(card.review_average)), (2, 4.5))
        self.assertIsNone(self.card(self.other).review_count)
        page = self.client.get(self.product.get_absolute_url())
        self.assertContains(page, "Verified purchase", count=2)
        self.assertNotContains(page, "Never bought it")
        empty = self.client.get(self.other.get_absolute_url())
        self.assertContains(empty, "No reviews yet")
        self.assertNotContains(empty, "Verified purchase")

    def test_waiting_reviews_stay_hidden(self):
        buy(self.rima, self.product)
        self.review(self.rima, 5, approved=False, body="Waiting for staff")
        self.assertIsNone(self.card().review_count)
        self.assertNotContains(self.client.get(self.product.get_absolute_url()), "Waiting for staff")

    def test_every_other_order_state_is_not_a_completed_purchase(self):
        order = buy(self.rima, self.product)
        self.review(self.rima, 5)
        for status in Order.Status.values:
            Order.objects.filter(pk=order.pk).update(status=status)
            self.assertEqual(self.card().review_count, 1 if status == "delivered" else None, status)
        Order.objects.filter(pk=order.pk).update(status="delivered")
        order.items.update(returned_quantity=1)  # the whole line came back
        self.assertIsNone(self.card().review_count)
        self.client.force_login(self.rima)
        self.review(self.nadia, 3)
        self.assertNotContains(self.client.get(self.product.get_absolute_url()), "Verified purchase")

    def test_two_orders_do_not_count_a_review_twice(self):
        buy(self.rima, self.product)
        buy(self.rima, self.product)
        self.review(self.rima, 3)
        self.assertEqual(self.card().review_count, 1)

    def test_cards_link_the_count_to_that_products_reviews(self):
        buy(self.rima, self.product)
        self.review(self.rima, 4)
        link = f'href="{self.product.get_absolute_url()}#reviews"'
        for url in (reverse("catalog:category", args=["women"]), reverse("marketplace:grid"), "/search/?q=silk"):
            page = self.client.get(url)
            self.assertContains(page, link, count=1)
            self.assertContains(page, "(1 review)")
        self.assertContains(self.client.get(reverse("marketplace:grid")), "No reviews yet", count=1)
        self.assertContains(self.client.get(self.product.get_absolute_url()), 'id="reviews"')

    def test_staff_see_which_reviews_have_a_purchase(self):
        buy(self.rima, self.product)
        self.review(self.rima, 4)
        self.review(self.karim, 5)
        self.client.force_login(User.objects.create_superuser("admin@example.com", "x"))
        page = self.client.get(reverse("dashboard:crud", args=["reviews"]), {"show": "shown"})
        self.assertContains(page, "Verified purchase")
        self.assertContains(page, "No completed purchase")


class BrandTests(StoreTestCase):
    def test_pages_and_messages_use_the_saved_name(self):
        settings_row = load_settings()
        self.assertEqual(settings_row.brand_name, "RATLY")
        settings_row.brand_name = "Shoe House"  # nothing may be typed into a template
        settings_row.slogan = settings_row.footer_text = ""
        settings_row.save()
        for url in ("/", reverse("accounts:login"), reverse("accounts:register"), reverse("dashboard:login")):
            page = self.client.get(url).content.decode()
            self.assertIn("Shoe House", page, url)
            self.assertNotRegex(page, "RATLY|AVENZO")
        User.objects.create_user("a@example.com", "x")
        self.client.post(reverse("accounts:password_reset"), {"email": "a@example.com"})
        self.assertIn("Shoe House", mail.outbox[0].subject)
        self.client.force_login(User.objects.create_superuser("admin@example.com", "x"))
        self.assertContains(self.client.get(reverse("dashboard:overview")), "Shoe House Admin")
        self.assertContains(self.client.get("/admin/"), "Shoe House administration")


class ChatTests(ActionCase):
    def test_conversations_show_the_current_name_and_keep_former_sellers(self):
        page = self.staff.get(self.inbox, {"c": self.conversation.pk, "state": "all"})
        self.assertContains(page, "with RATLY")
        rows = Conversation.objects.filter(pk=self.conversation.pk)
        change = import_module("apps.marketplace.migrations.0007_store_name_from_settings").use_current_name
        for saved, shown in (("AVENZO", "RATLY"), ("FASHION STORE", "RATLY"), ("Dhaka Footwear Ltd", "Dhaka Footwear Ltd")):
            rows.update(supplier_name=saved)
            change(apps, None)
            self.assertEqual(rows.get().seller_name, shown)
        self.assertEqual(self.conversation.messages.get().body, self.first.body)

    def test_photos_open_in_the_popup_and_pdfs_download(self):
        before = self.conversation.messages.last().pk
        self.client.post(self.page, {"body": "", "attachment": photo("shoe.png")}, **FETCH)
        image = self.conversation.messages.last()
        url = reverse("marketplace:attachment", args=[image.pk])
        pages = (self.client.get(self.page), self.staff.get(self.inbox, {"c": self.conversation.pk, "state": "all"}))
        for page in pages:
            self.assertContains(page, "data-chat-viewer")
            self.assertContains(page, 'aria-label="Close photo"')
            self.assertContains(page, f'href="{url}" target="_blank" rel="noopener" data-chat-photo')
        for client, side in ((self.client, ""), (self.staff, "staff")):  # the same markup in an automatic update
            self.assertIn("data-chat-photo", self.poll(client, before, 0, side)["html"])
        pdf = SimpleUploadedFile("guide.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")
        self.client.post(self.page, {"body": "", "attachment": pdf}, **FETCH)
        message = self.conversation.messages.last()
        self.assertNotIn("data-chat-photo", self.poll(self.client, image.pk, 0)["html"])
        response = self.staff.get(reverse("marketplace:attachment", args=[message.pk]))
        self.assertIn("attachment", response["Content-Disposition"])
        stranger = Client()
        self.assertNotEqual(stranger.get(url).status_code, 200)
        stranger.force_login(User.objects.create_user("stranger@example.com", "x"))
        self.assertIn(stranger.get(url).status_code, (403, 404))

    def tearDown(self):
        cache.clear()
        super().tearDown()
