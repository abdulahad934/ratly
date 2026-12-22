"""B2B product page: gallery, options with their own SKU/price/photo/stock, live tier prices, Buy now,
specifications, certifications, shipping, samples, messages and quotation requests answered by the store.
Run with: python manage.py test tests.test_product_page"""
import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts.models import User
from apps.cart.models import CartItem
from apps.catalog.models import (Color, PriceTier, Product, ProductCertificate, ProductImage, ProductSpec,
                                 ProductVariant, ShippingOption)
from apps.marketplace.models import Conversation, Message, QuotationRequest, Quote, SampleRequest
from apps.marketplace.trade import unread_count
from apps.orders.models import Order
from apps.stock import services as stock

from .test_marketplace import MarketTestCase, photo
from .shopper import signed_in


class GadgetTestCase(MarketTestCase):
    """A power bank with colour x capacity options, sold by the store, with wholesale tiers.
    self.staff answers customers for the store (the Super Admin here)."""

    def setUp(self):
        super().setUp()
        self.staff = self.admin
        self.product.moq, self.product.price = 2, Decimal("450")
        self.product.save()
        for q, p in ((100, "390"), (500, "355")):
            PriceTier.objects.create(product=self.product, min_quantity=q, price=Decimal(p))
        self.variant.delete()
        self.black = Color.objects.create(name="Black", hex_code="#111111")
        self.img = ProductImage.objects.create(product=self.product, image=photo("black.png"), order=0)
        self.big = ProductVariant.objects.create(product=self.product, color=self.black,
                                                 attributes=[["Capacity", "20000 mAh"]],
                                                 price_adjustment=Decimal("60"), image=self.img)
        self.small = ProductVariant.objects.create(product=self.product, color=self.black,
                                                   attributes=[["Capacity", "10000 mAh"]])
        for v in (self.big, self.small):
            stock.adjust(v, 300, stock.R.OPENING)
        self.buyer = User.objects.create_user("buyer@example.com", "x", first_name="Rafi")


class OptionTests(GadgetTestCase):
    def test_options_label_sku_and_uniqueness(self):
        self.assertEqual(self.big.options, [("Colour", "Black"), ("Capacity", "20000 mAh")])
        self.assertEqual(self.big.label, "Black / 20000 mAh")
        self.assertEqual(self.big.sku, "T-1-BLACK-20000-MAH")
        self.big.own_sku = "PB-20K-BK"
        self.assertEqual(self.big.sku, "PB-20K-BK")
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductVariant.objects.create(product=self.product, color=self.black, attributes=[["capacity", "20000 MAH"]])

    def test_option_price_difference_applies_to_every_tier_in_cart_and_order(self):
        self.assertEqual(self.big.unit_price(2), Decimal("510"))
        self.assertEqual(self.big.unit_price(150), Decimal("450"))
        self.assertEqual(self.product.price_range, (Decimal("355"), Decimal("510")))
        self.client.post(reverse("cart:add"), {"variant": self.big.pk, "quantity": 120})
        item = CartItem.objects.get()
        self.assertEqual(item.variant, self.big)
        self.checkout(expected_goods=str(Decimal("450") * 120))
        order = Order.objects.latest("id")
        line = order.items.get()
        self.assertEqual((line.unit_price, line.quantity, line.options), (Decimal("450"), 120, "Black / 20000 mAh"))

    def test_moq_is_still_enforced_with_options(self):
        self.client.post(reverse("cart:add"), {"variant": self.small.pk, "quantity": 1})
        self.assertFalse(CartItem.objects.exists())

    def test_buy_now_adds_the_item_and_opens_checkout(self):
        buy = {"variant": self.small.pk, "quantity": 5, "buy_now": "1"}
        response = self.client.post(reverse("cart:add"), buy)  # a guest signs in first; the item waits in the bag
        self.assertRedirects(response, f"{reverse('accounts:login')}?next=%2Fcheckout%2F", fetch_redirect_response=False)
        self.assertEqual(CartItem.objects.get().quantity, 5)
        CartItem.objects.all().delete()
        signed_in(self.client)
        response = self.client.post(reverse("cart:add"), buy)
        self.assertRedirects(response, reverse("orders:checkout"), fetch_redirect_response=False)
        self.assertEqual(CartItem.objects.get().quantity, 5)


class ProductPageTests(GadgetTestCase):
    def test_page_shows_b2b_information_from_real_data_only(self):
        ProductSpec.objects.create(product=self.product, group="Battery", name="Capacity", value="20000 mAh")
        ProductCertificate.objects.create(product=self.product, name="CE", number="CE-1")
        ShippingOption.objects.create(product=self.product, method="air", days_min=10, days_max=15)
        self.product.sample_price, self.product.dispatch_days, self.product.ships_from = Decimal("520"), 3, "CN"
        self.product.save()
        page = self.client.get(self.product.get_absolute_url())
        for text in ("data-gallery", "data-fullscreen", 'data-group="Colour"', 'data-group="Capacity"',
                     "2-99 pieces", "100-499 pieces", "Specifications", "20000 mAh", "Certifications", "CE-1",
                     "Air freight", "Ships from <b>China</b>", "Get sample", "Message us about this product",
                     "Request quotation", "Buy Now", "Add to Cart"):
            self.assertContains(page, text)
        # No invented numbers: no reviews and no sales yet, and no verification badge.
        self.assertContains(page, "No reviews yet")
        self.assertNotContains(page, " sold<")
        self.assertNotContains(page, "mk-verified\">")
        self.assertNotContains(page, "Fabric and care")
        self.assertNotContains(page, 'id="size-guide"')  # only footwear has one

    def test_video_and_certificate_uploads_are_checked_by_content(self):
        from django.core.exceptions import ValidationError
        from apps.catalog.models import validate_document, validate_video
        with self.assertRaises(ValidationError):
            validate_video(SimpleUploadedFile("clip.mp4", b"not really a video at all"))
        validate_video(SimpleUploadedFile("clip.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 20))
        with self.assertRaises(ValidationError):
            validate_document(SimpleUploadedFile("cert.pdf", b"<html>fake</html>"))
        validate_document(SimpleUploadedFile("cert.pdf", b"%PDF-1.4 test"))

    def test_draft_products_are_hidden(self):
        self.product.status = Product.Status.DRAFT
        self.product.save()
        self.assertEqual(self.client.get(self.product.get_absolute_url()).status_code, 404)


class MessageTests(GadgetTestCase):
    def test_chat_inquiry_reply_and_unread(self):
        url = reverse("marketplace:contact", args=[self.product.slug])
        self.assertEqual(self.client.get(url).status_code, 302)  # sign in first
        self.client.force_login(self.buyer)
        self.client.post(url + "?kind=inquiry", {"kind": "inquiry", "body": "Price for 500?", "quantity": "500"})
        conversation = Conversation.objects.get()
        self.assertEqual((conversation.kind, conversation.quantity), ("inquiry", 500))
        self.assertEqual(unread_count(self.staff), 1)
        seller = self.client_class()
        seller.force_login(self.staff)
        self.assertContains(seller.get(reverse("marketplace:inbox") + "?box=selling"), self.product.name)
        seller.post(conversation.get_absolute_url(), {"body": "BDT 355 each, 7 days."})
        self.assertEqual(unread_count(self.staff), 0)
        self.assertEqual(unread_count(self.buyer), 1)
        self.assertContains(self.client.get(conversation.get_absolute_url()), "BDT 355 each")
        self.assertEqual(unread_count(self.buyer), 0)
        # Chat now continues the open conversation about this product instead of starting a new one.
        self.client.post(url, {"kind": "chat", "body": "Hi"})
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertRedirects(self.client.get(url), conversation.get_absolute_url())

    def test_nobody_else_can_open_a_conversation(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse("marketplace:contact", args=[self.product.slug]), {"kind": "chat", "body": "Hi"})
        conversation = Conversation.objects.get()
        stranger = User.objects.create_user("stranger@example.com", "x")
        other = self.client_class()
        other.force_login(stranger)
        self.assertEqual(other.get(conversation.get_absolute_url()).status_code, 404)
        self.assertEqual(other.post(conversation.get_absolute_url(), {"body": "x"}).status_code, 404)
        self.assertEqual(Message.objects.count(), 1)

    def test_store_products_are_answered_by_staff_with_permission(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse("marketplace:contact", args=[self.product.slug]), {"kind": "chat", "body": "Hi"})
        conversation = Conversation.objects.get()
        staff = self.client_class()
        staff.force_login(self.admin)
        self.assertEqual(staff.get(conversation.get_absolute_url()).status_code, 200)
        plain_staff = User.objects.create_user("clerk@example.com", "x", is_staff=True)
        staff.force_login(plain_staff)
        self.assertEqual(staff.get(conversation.get_absolute_url()).status_code, 404)


class QuotationTests(GadgetTestCase):
    def rfq(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse("marketplace:rfq_new") + f"?product={self.product.slug}", {
            "product": self.product.slug, "title": "Power banks", "details": "Black, 20000 mAh, logo print",
            "quantity": "1000", "unit": "piece", "deliver_to": "Dhaka, Bangladesh"})
        return QuotationRequest.objects.get()

    def test_product_rfq_is_quoted_by_the_store_and_accepted_by_the_buyer(self):
        rfq = self.rfq()
        self.assertEqual((rfq.product, rfq.open_to_all), (self.product, False))
        for user in (User.objects.create_user("other@example.com", "x"),
                     User.objects.create_user("clerk@example.com", "x", is_staff=True)):
            other = self.client_class()
            other.force_login(user)
            self.assertEqual(other.get(rfq.get_absolute_url()).status_code, 404)
        seller = self.client_class()
        seller.force_login(self.staff)
        self.assertContains(seller.get(reverse("marketplace:rfqs") + "?box=selling"), "Power banks")
        seller.post(rfq.get_absolute_url(), {"unit_price": "330", "lead_time_days": "12", "note": "Logo included"})
        quote = Quote.objects.get()
        self.assertEqual((quote.from_name, quote.total), ("", Decimal("330000")))
        self.assertContains(self.client.get(rfq.get_absolute_url()), "Logo included")
        self.client.post(reverse("marketplace:quote_accept", args=[quote.pk]))
        rfq.refresh_from_db()
        quote.refresh_from_db()
        self.assertEqual((rfq.status, quote.accepted), ("closed", True))
        self.assertTrue(Conversation.objects.filter(buyer=self.buyer, product=self.product).exists())
        # A closed request takes no more quotes, and only the buyer can accept.
        seller.post(rfq.get_absolute_url(), {"unit_price": "1", "lead_time_days": "1"})
        self.assertEqual(Quote.objects.get().unit_price, Decimal("330"))

    def test_general_rfq_is_answered_by_store_staff_only(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse("marketplace:rfq_new"), {
            "title": "USB-C cables", "details": "1 m, braided", "quantity": "5000", "unit": "piece",
            "deliver_to": "Chattogram"})
        rfq = QuotationRequest.objects.get()
        self.assertTrue(rfq.open_to_all)
        seller = self.client_class()
        seller.force_login(self.staff)
        self.assertEqual(seller.get(rfq.get_absolute_url()).status_code, 200)
        self.assertContains(seller.get(reverse("marketplace:rfqs") + "?box=selling"), "USB-C cables")
        seller.force_login(self.seller)  # an ordinary customer
        self.assertEqual(seller.get(rfq.get_absolute_url()).status_code, 404)


class SampleTests(GadgetTestCase):
    def test_sample_request_limits_and_seller_updates(self):
        url = reverse("marketplace:sample_new", args=[self.product.slug])
        self.client.force_login(self.buyer)
        self.assertRedirects(self.client.get(url), self.product.get_absolute_url())  # no sample price set
        self.product.sample_price, self.product.sample_max_quantity = Decimal("520"), 2
        self.product.save()
        data = {"variant": self.big.pk, "quantity": "3", "phone": "01712345678", "address": "House 1, Dhaka"}
        self.assertContains(self.client.post(url, data), "less than or equal to 2")
        self.client.post(url, {**data, "quantity": "2"})
        sample = SampleRequest.objects.get()
        self.assertEqual((sample.unit_price, sample.total, sample.options), (Decimal("520"), Decimal("1040"),
                                                                             "Black / 20000 mAh"))
        seller = self.client_class()
        seller.force_login(self.staff)
        page = reverse("marketplace:sample", args=[sample.pk])
        self.assertContains(seller.post(page, {"status": "declined"}), "Tell the buyer why")
        seller.post(page, {"status": "accepted", "seller_note": "Total BDT 1,200 with courier; pay by bKash."})
        sample.refresh_from_db()
        self.assertEqual(sample.status, "accepted")
        self.client.post(page, {"cancel": "1"})  # too late to cancel once accepted
        sample.refresh_from_db()
        self.assertEqual(sample.status, "accepted")
        stranger = self.client_class()
        stranger.force_login(User.objects.create_user("s2@example.com", "x"))
        self.assertEqual(stranger.get(page).status_code, 404)


class AdminProductTests(GadgetTestCase):
    def test_editing_a_product_keeps_its_sizes_and_colours(self):
        """Regression: opening and saving the product form must not remove existing options."""
        plain = Product.objects.create(name="Cable", sku="C-1", category=self.women, price=100)
        ProductVariant.objects.create(product=plain, size=self.size, color=self.color)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:product", args=[plain.pk]))
        form = page.context["form"]
        self.assertEqual(list(form["sizes"].initial), [self.size])
        self.assertEqual(list(form["colors"].initial), [self.color])

    def test_specs_certificates_and_shipping_are_saved_from_the_product_form(self):
        self.client.force_login(self.admin)
        data = {"name": "Power bank", "sku": "T-1", "category": self.women.pk, "price": "450", "status": "active",
                "new_stock": "0", "moq": "2", "unit": "piece", "sample_price": "520", "ships_from": "CN",
                "dispatch_days": "3"}
        for prefix, rows in (("specs", [{"group": "Battery", "name": "Capacity", "value": "20000 mAh", "order": "1"}]),
                             ("certs", [{"name": "CE", "number": "X1"}]),
                             ("shipping", [{"method": "sea", "days_min": "25", "days_max": "35"}])):
            data.update({f"{prefix}-TOTAL_FORMS": str(len(rows)), f"{prefix}-INITIAL_FORMS": "0",
                         f"{prefix}-MIN_NUM_FORMS": "0", f"{prefix}-MAX_NUM_FORMS": "80"})
            for n, row in enumerate(rows):
                data.update({f"{prefix}-{n}-{k}": v for k, v in row.items()})
        response = self.client.post(reverse("dashboard:product", args=[self.product.pk]), data)
        self.assertRedirects(response, reverse("dashboard:product", args=[self.product.pk]))
        self.product.refresh_from_db()
        self.assertEqual((self.product.sample_price, self.product.origin, self.product.dispatch_days),
                         (Decimal("520"), "CN", 3))
        self.assertEqual(self.product.specs.get().value, "20000 mAh")
        self.assertEqual(self.product.certificates.get().name, "CE")
        self.assertEqual(self.product.shipping_options.get().method, "sea")
        # Options with other attributes are not touched by the colour/size tick boxes.
        self.assertEqual(self.product.variants.count(), 2)

    def test_options_page_adds_changes_and_stocks_options(self):
        self.client.force_login(self.admin)
        url = reverse("dashboard:product_variants", args=[self.product.pk])
        page = self.client.get(url)
        self.assertContains(page, "Capacity: 20000 mAh")
        formset = page.context["formset"]
        data = {"v-TOTAL_FORMS": "3", "v-INITIAL_FORMS": "2", "v-MIN_NUM_FORMS": "0", "v-MAX_NUM_FORMS": "300"}
        for n, form in enumerate(formset.forms[:2]):
            v = form.instance
            data.update({f"v-{n}-id": v.pk, f"v-{n}-color": self.black.pk, f"v-{n}-other": f"Capacity: {v.attributes[0][1]}",
                         f"v-{n}-price_adjustment": str(v.price_adjustment), f"v-{n}-stock": "300",
                         f"v-{n}-old_stock": "300"})
        data["v-0-stock"] = "250"  # a correction
        data.update({"v-2-color": self.black.pk, "v-2-other": "Capacity: 30000 mAh; Package: Gift box",
                     "v-2-price_adjustment": "120", "v-2-own_sku": "PB-30K", "v-2-stock": "40"})
        response = self.client.post(url, data)
        self.assertRedirects(response, url)
        new = ProductVariant.objects.get(own_sku="PB-30K")
        self.assertEqual((new.label, new.stock, new.price_adjustment),
                         ("Black / 30000 mAh / Gift box", 40, Decimal("120")))
        first = formset.forms[0].instance
        first.refresh_from_db()
        self.assertEqual(first.stock, 250)
        # The same options twice are refused.
        data.update({"v-TOTAL_FORMS": "4", "v-INITIAL_FORMS": "3", "v-2-id": new.pk, "v-2-old_stock": "40",
                     "v-3-color": self.black.pk, "v-3-other": "capacity: 30000 mAh; package: gift box"})
        self.assertContains(self.client.post(url, data), "same colour, size and other options")
