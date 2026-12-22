"""Run with: python manage.py test"""
import base64
import io
import json
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import User
from apps.cart.models import CartItem, WishlistItem
from apps.catalog.models import Category, Color, Inventory, Product, ProductVariant, Review, Size
from apps.core.templatetags.store import bdt
from apps.orders.models import Coupon, Order
from apps.orders.services import OrderError, change_status
from apps.payments.gateways import GatewayError, Nagad, Result
from apps.payments.models import Payment
from apps.payments.services import finalise

from .shopper import signed_in

MEDIA = tempfile.mkdtemp()
BKASH = {"sandbox": True, "app_key": "k", "app_secret": "s", "username": "u", "password": "p"}
NO_BKASH = dict.fromkeys(BKASH, "") | {"sandbox": True}
GATEWAY = "apps.payments.gateways.Bkash."


@override_settings(MEDIA_ROOT=MEDIA, BKASH=NO_BKASH)
class StoreTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.women = Category.objects.create(name="Women", slug="women")
        self.size = Size.objects.create(name="M")
        self.color = Color.objects.create(name="Ivory", hex_code="#ffffff")
        self.product = Product.objects.create(name="Silk Dress", sku="T-1", category=self.women, price=1000)
        self.variant = ProductVariant.objects.create(product=self.product, size=self.size, color=self.color)
        self.set_stock(5)

    def set_stock(self, n):
        Inventory.objects.filter(variant=self.variant).update(quantity=n)

    @property
    def stock(self):
        return Inventory.objects.get(variant=self.variant).quantity

    def add(self, quantity=1, client=None):
        return (client or self.client).post(reverse("cart:add"), {"variant": self.variant.pk, "quantity": quantity})

    def checkout(self, client=None, **changes):
        data = {"full_name": "Test Customer", "phone": "+880 1712-345678", "email": "c@example.com",
                "address": "House 1", "area": "Gulshan", "district": "Dhaka", "payment_method": "cod",
                "expected_goods": "1000", **changes}
        signed_in(client or self.client)
        return (client or self.client).post(reverse("orders:checkout"), data)

    def order(self, **changes):
        self.add()
        self.checkout(**changes)
        return Order.objects.latest("id")


class CartTests(StoreTestCase):
    def test_quantity_never_exceeds_stock(self):
        self.add(4)
        self.add(4)
        self.assertEqual(CartItem.objects.get().quantity, 5)

    def test_hidden_or_sold_out_products_cannot_be_added(self):
        self.set_stock(0)
        self.add()
        self.set_stock(5)
        Product.objects.update(status="draft")
        self.add()
        self.assertFalse(CartItem.objects.exists())

    def test_cannot_change_another_visitors_bag(self):
        self.add()
        item = CartItem.objects.get()
        response = Client().post(reverse("cart:update", args=[item.pk]), {"quantity": 0})
        self.assertEqual(response.status_code, 404)

    def test_guest_bag_and_wishlist_move_into_account(self):
        User.objects.create_user("a@example.com", "Str0ng-pass!")
        self.add(2)
        self.client.post(reverse("cart:wishlist_toggle", args=[self.product.pk]))
        self.client.post(reverse("accounts:login"), {"username": "A@Example.com", "password": "Str0ng-pass!"})
        self.assertEqual(CartItem.objects.get(cart__user__email="a@example.com").quantity, 2)
        self.assertEqual(WishlistItem.objects.count(), 1)

    def test_csrf_is_enforced_for_guests(self):
        self.assertEqual(self.add(client=Client(enforce_csrf_checks=True)).status_code, 403)


class CheckoutTests(StoreTestCase):
    def test_cash_on_delivery_order(self):
        self.add(2)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.checkout(expected_goods="2000")
        order = Order.objects.get()
        self.assertRedirects(response, order.get_absolute_url())
        self.assertEqual((order.total, order.phone, order.status), (Decimal(2080), "01712345678", "pending"))
        self.assertEqual(self.stock, 3)
        self.assertFalse(CartItem.objects.exists())
        self.assertIn(order.number, mail.outbox[0].subject)

    def test_delivery_charges(self):
        self.assertEqual(self.order(district="Sylhet").delivery_charge, 130)
        Product.objects.update(price=5000)
        self.assertEqual(self.order(district="Sylhet", expected_goods="5000").delivery_charge, 0)

    def test_price_change_must_be_reviewed(self):
        self.add()
        Product.objects.update(price=1500)
        self.checkout()
        self.assertFalse(Order.objects.exists())
        self.assertEqual(self.stock, 5)

    def test_last_item_sells_once(self):
        self.set_stock(1)
        other = Client()
        self.add()
        self.add(client=other)
        self.checkout()
        self.checkout(client=other)
        self.assertEqual((Order.objects.count(), self.stock), (1, 0))

    def test_invalid_phone_and_unconfigured_payment_are_refused(self):
        self.add()
        self.checkout(phone="12345")
        self.checkout(payment_method="bkash")
        self.assertFalse(Order.objects.exists())

    def test_orders_survive_product_deletion(self):
        order = self.order()
        self.product.delete()
        self.assertEqual(order.items.get().name, "Silk Dress")
        self.assertContains(self.client.get(order.get_absolute_url()), "Silk Dress")

    def test_account_orders_are_private(self):
        owner = User.objects.create_user("a@example.com", "x")
        self.client.force_login(owner)
        order = self.order()
        stranger = Client()
        stranger.force_login(User.objects.create_user("b@example.com", "x"))
        self.assertEqual(stranger.get(order.get_absolute_url()).status_code, 404)
        self.assertEqual(stranger.post(reverse("orders:cancel", args=[order.token])).status_code, 404)
        self.assertEqual(Client().get(order.get_absolute_url()).status_code, 302)

    def test_tracking_needs_matching_phone_and_hides_address(self):
        order = self.order()
        url = reverse("orders:track")
        self.assertContains(self.client.post(url, {"number": order.number, "phone": "01812345678"}), "could not find")
        page = self.client.post(url, {"number": order.number.lower(), "phone": "01712345678"})
        self.assertContains(page, "Order placed")
        self.assertNotContains(page, "House 1")


class CouponTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.coupon = Coupon.objects.create(code="save10", value=10, min_order=500, once_per_customer=True)

    def apply(self):
        return self.client.post(reverse("cart:coupon"), {"code": "Save10"}, headers={"X-Requested-With": "fetch"}).json()

    def test_discount_use_and_release(self):
        self.add()
        self.assertTrue(self.apply()["ok"])
        self.checkout(expected_goods="900")
        order = Order.objects.get()
        self.assertEqual((order.discount, order.total), (100, 980))
        self.coupon.refresh_from_db()
        self.assertEqual(self.coupon.used_count, 1)
        self.client.post(reverse("orders:cancel", args=[order.token]))
        self.coupon.refresh_from_db()
        self.assertEqual((self.coupon.used_count, self.stock), (0, 5))

    def test_once_per_customer_is_checked_by_phone(self):
        self.add()
        self.apply()
        self.checkout(expected_goods="900")
        self.add()
        self.apply()
        self.checkout(expected_goods="900")
        self.assertEqual(Order.objects.count(), 1)

    def test_expired_minimum_and_limits(self):
        self.add()
        for change in ({"ends_at": timezone.now() - timedelta(days=1)}, {"ends_at": None, "min_order": 5000},
                       {"min_order": 0, "usage_limit": 0}, {"usage_limit": None, "is_active": False}):
            Coupon.objects.update(**change)
            self.assertFalse(self.apply()["ok"], change)


class StatusTests(StoreTestCase):
    def test_cod_is_paid_on_delivery_then_refunded_after_return(self):
        order = self.order()
        for status in ("confirmed", "shipped", "delivered"):
            order = change_status(order, status)
        self.assertEqual(order.payment_status, "paid")
        order = change_status(order, "returned")
        self.assertEqual((order.payment_status, self.stock), ("refund_due", 4))

    def test_steps_cannot_be_skipped_or_repeated(self):
        order = self.order()
        with self.assertRaises(OrderError):
            change_status(order, "delivered")
        change_status(order, "cancelled")
        with self.assertRaises(OrderError):
            change_status(order, "cancelled")
        self.assertEqual(self.stock, 5)


@override_settings(BKASH=BKASH)
class PaymentTests(StoreTestCase):
    def start(self):
        self.add()
        with patch(GATEWAY + "create", return_value=("PID1", "https://sandbox.example/pay")):
            response = self.checkout(payment_method="bkash")
        self.assertEqual(response["Location"], "https://sandbox.example/pay")
        return Payment.objects.get()

    def result(self, payment, **changes):
        return Result(**{"paid": True, "transaction_id": "TRX1", "amount": payment.amount,
                         "reference": payment.reference, **changes})

    def back(self, payment, status="success"):
        return self.client.get(reverse("payments:callback", args=[payment.reference]), {"status": status})

    def test_verified_payment_confirms_order_once(self):
        payment = self.start()
        self.assertEqual(payment.order.status, "awaiting_payment")
        with patch(GATEWAY + "confirm", return_value=self.result(payment)) as confirm:
            self.back(payment)
            self.back(payment)
        order = Order.objects.get()
        self.assertEqual((order.status, order.payment_status, confirm.call_count), ("confirmed", "paid", 1))

    def test_success_in_the_url_alone_is_never_believed(self):
        payment = self.start()
        with patch(GATEWAY + "confirm", return_value=Result(paid=False)):
            self.back(payment)
        self.assertEqual(Order.objects.get().payment_status, "unpaid")
        with patch(GATEWAY + "confirm", side_effect=GatewayError):
            self.back(payment)
        self.assertEqual(Order.objects.get().payment_status, "unpaid")

    def test_wrong_amount_or_reference_is_rejected(self):
        for change in ({"amount": Decimal(1)}, {"reference": "OTHER"}):
            payment = self.start()
            self.assertFalse(finalise(payment, self.result(payment, **change)))
            self.assertEqual(Order.objects.get().payment_status, "unpaid")
            Payment.objects.all().delete()
            Order.objects.all().delete()

    def test_cancelled_order_is_not_captured(self):
        payment = self.start()
        change_status(payment.order, "cancelled")
        with patch(GATEWAY + "confirm") as confirm, patch(GATEWAY + "query", return_value=Result(paid=False)):
            self.back(payment)
        confirm.assert_not_called()

    def test_late_money_becomes_a_refund(self):
        payment = self.start()
        change_status(payment.order, "cancelled")
        finalise(payment, self.result(payment))
        order = Order.objects.get()
        self.assertEqual((order.status, order.payment_status), ("cancelled", "refund_due"))

    def test_expiry_checks_gateway_then_releases_stock(self):
        payment = self.start()
        old = timezone.now() - timedelta(hours=3)
        Order.objects.update(created_at=old)
        Payment.objects.update(created_at=old)
        with patch(GATEWAY + "query", side_effect=GatewayError):
            call_command("expire_unpaid_orders", stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual((Order.objects.get().status, self.stock), ("awaiting_payment", 4))
        with patch(GATEWAY + "query", return_value=Result(paid=False)):
            call_command("expire_unpaid_orders", stdout=io.StringIO())
        self.assertEqual((Order.objects.get().status, self.stock), ("cancelled", 5))
        self.assertEqual(payment.order_id, Order.objects.get().pk)

    def test_expiry_keeps_an_order_that_was_paid(self):
        payment = self.start()
        old = timezone.now() - timedelta(hours=3)
        Order.objects.update(created_at=old)
        Payment.objects.update(created_at=old)
        with patch(GATEWAY + "query", return_value=self.result(payment)):
            call_command("expire_unpaid_orders", stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual((Order.objects.get().status, self.stock), ("confirmed", 4))


    def test_customer_cannot_cancel_an_order_they_already_paid(self):
        payment = self.start()
        with patch(GATEWAY + "query", return_value=self.result(payment)):
            self.client.post(reverse("orders:cancel", args=[payment.order.token]))
        self.assertEqual(Order.objects.get().status, "confirmed")


class NagadTests(StoreTestCase):
    def test_messages_are_encrypted_signed_and_checked(self):
        gateway_key, merchant_key = (rsa.generate_private_key(65537, 2048) for _ in range(2))
        public = gateway_key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        private = merchant_key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption())
        conf = {"sandbox": True, "merchant_id": "M", "merchant_number": "01", "gateway_public_key":
                base64.b64encode(public).decode(), "merchant_private_key": base64.b64encode(private).decode()}
        with override_settings(NAGAD=conf):
            nagad = Nagad()
            sealed = nagad._seal({"orderId": "X"})
            raw = gateway_key.decrypt(base64.b64decode(sealed["sensitiveData"]), padding.PKCS1v15())
            merchant_key.public_key().verify(base64.b64decode(sealed["signature"]), raw, padding.PKCS1v15(),
                                             hashes.SHA256())
            self.assertEqual(json.loads(raw), {"orderId": "X"})

            answer = json.dumps({"paymentReferenceId": "R"}).encode()
            reply = {"sensitiveData": base64.b64encode(merchant_key.public_key().encrypt(answer, padding.PKCS1v15())),
                     "signature": base64.b64encode(gateway_key.sign(answer, padding.PKCS1v15(), hashes.SHA256()))}
            self.assertEqual(nagad._open(reply)["paymentReferenceId"], "R")
            reply["signature"] = base64.b64encode(merchant_key.sign(answer, padding.PKCS1v15(), hashes.SHA256()))
            with self.assertRaises(GatewayError):
                nagad._open(reply)


class CatalogueTests(StoreTestCase):
    def test_search_filters_and_hidden_products(self):
        self.assertContains(self.client.get("/search/?q=silk"), "Silk Dress")
        self.assertContains(self.client.get("/search/?q=ivory"), "Silk Dress")
        self.assertNotContains(self.client.get("/shop/women/?min=2000"), "Silk Dress")
        self.assertContains(self.client.get(f"/shop/women/?size={self.size.pk}&stock=1"), "Silk Dress")
        self.women.is_active = False
        self.women.save()
        self.assertEqual(self.client.get(self.product.get_absolute_url()).status_code, 404)

    def test_popularity_follows_real_orders_and_search_by_department(self):
        other = Product.objects.create(name="Plain Bag", sku="T-2", category=self.women, price=500, is_featured=True)
        names = lambda: [p.name for p in self.client.get("/popular/").context["page"]]
        self.assertEqual(names()[0], other.name)
        order = self.order()
        self.assertEqual(names()[0], "Silk Dress")
        change_status(order, "cancelled")
        self.assertEqual(names()[0], other.name)
        Category.objects.create(name="Men", slug="men")
        self.assertContains(self.client.get("/search/suggest/?q=silk&cat=women"), "Silk Dress")
        self.assertNotContains(self.client.get("/search/?q=silk&cat=men"), "Silk Dress")

    def test_mega_menu_groups_hide_inactive_categories(self):
        sarees = Category.objects.create(name="Sarees", parent=self.women, group="Ethnic wear")
        hidden = Category.objects.create(name="Panjabi", parent=self.women, group="Ethnic wear", is_active=False)
        Category.objects.create(name="Shawls", parent=self.women, group="Ethnic wear")
        for n, category in enumerate((sarees, hidden)):
            Product.objects.create(name=f"Item {n}", sku=f"MENU-{n}", category=category, price=100)
        page = self.client.get("/")
        self.assertContains(page, "Ethnic wear")
        self.assertContains(page, "?sub=sarees")
        self.assertNotContains(page, "Panjabi")
        self.assertNotContains(page, "Shawls")  # nothing to sell in it yet

    def test_review_needs_delivery_and_approval(self):
        user = User.objects.create_user("a@example.com", "x", first_name="Rima")
        self.client.force_login(user)
        url = reverse("catalog:review", args=[self.product.slug])
        data = {"rating": 5, "body": "Beautiful <b>fabric</b>"}
        self.client.post(url, data)
        self.assertFalse(Review.objects.exists())
        order = self.order()
        Order.objects.filter(pk=order.pk).update(status="delivered")
        self.client.post(url, data)
        self.assertNotContains(self.client.get(self.product.get_absolute_url()), "Beautiful")
        Review.objects.update(is_approved=True)
        self.assertContains(self.client.get(self.product.get_absolute_url()), "Beautiful &lt;b&gt;fabric")

    def test_taka_formatting(self):
        self.assertEqual([bdt(n) for n in (950, 12800, 1234567, Decimal("10.5"))],
                         ["৳950", "৳12,800", "৳12,34,567", "৳10.50"])


class DashboardTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("admin@example.com", "x")

    def photo(self):
        buf = io.BytesIO()
        Image.new("RGB", (60, 80), "beige").save(buf, "JPEG")
        return SimpleUploadedFile("photo.jpg", buf.getvalue(), "image/jpeg")

    def product_data(self, **changes):
        return {"name": "New Bag", "sku": "B-1", "category": self.women.pk, "price": "1500", "status": "active",
                "new_stock": 7, "sizes": [self.size.pk], "colors": [self.color.pk], **changes}

    def test_only_authorised_staff(self):
        urls = [reverse("dashboard:overview"), reverse("dashboard:crud", args=["coupons"]),
                reverse("dashboard:report_csv"), reverse("dashboard:product_new")]
        for url in urls:
            self.assertEqual(Client().get(url).status_code, 302, url)
        self.client.force_login(User.objects.create_user("c@example.com", "x"))
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.client.force_login(User.objects.create_user("limited@example.com", "x", is_staff=True))
        for url in urls[1:]:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        # Staff without a role get an empty home page: no figures, orders or stock.
        home = self.client.get(urls[0])
        self.assertEqual(home.status_code, 200)
        for private in (b"Revenue", b"Recent orders", b"Low stock", b"Net profit"):
            self.assertNotIn(private, home.content)

    def test_create_edit_and_delete_product(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:product_new"), self.product_data(new_images=[self.photo(), self.photo()]))
        product = Product.objects.get(sku="B-1")
        self.assertEqual((product.stock, product.images.count()), (7, 2))
        self.assertTrue(product.primary_image.image.name.endswith(".webp"))
        inventory = product.variants.get().inventory
        # Two were sold while the form was open: 7 -> 10 means +3, giving 8.
        Inventory.objects.filter(pk=inventory.pk).update(quantity=5)
        self.client.post(reverse("dashboard:product", args=[product.pk]), self.product_data(
            discount_price="1200", **{f"old-{inventory.pk}": 7, f"stock-{inventory.pk}": 10}))
        product = Product.objects.get(sku="B-1")
        self.assertEqual((product.stock, product.current_price), (8, 1200))
        self.client.post(reverse("dashboard:product_delete", args=[product.pk]))
        self.assertFalse(Product.objects.filter(sku="B-1").exists())

    def test_bad_discount_and_fake_image_are_refused(self):
        self.client.force_login(self.admin)
        fake = SimpleUploadedFile("x.jpg", b"<script>alert(1)</script>", "image/jpeg")
        url = reverse("dashboard:product_new")
        self.assertContains(self.client.post(url, self.product_data(new_images=[fake])), "valid")
        self.assertContains(self.client.post(url, self.product_data(discount_price="9999")), "must be lower")
        self.assertFalse(Product.objects.filter(sku="B-1").exists())

    def test_order_update_and_report(self):
        order = self.order(full_name="=HYPERLINK(1)")
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:order_update", args=[order.pk]), {"status": "confirmed"})
        order.refresh_from_db()
        self.assertEqual(order.status, "confirmed")
        self.assertContains(self.client.get(reverse("dashboard:reports")), "৳1,080")
        self.assertContains(self.client.get(reverse("dashboard:report_csv")), "'=HYPERLINK(1)")

    def test_login_is_rate_limited(self):
        for _ in range(9):
            page = self.client.post(reverse("accounts:login"), {"username": "admin@example.com", "password": "bad"})
        self.assertContains(page, "Too many sign-in attempts")


class AccountTests(StoreTestCase):
    def test_register_and_password_reset_email(self):
        self.client.post(reverse("accounts:register"), {
            "first_name": "Rima", "email": "Rima@Example.com", "phone": "01712345678",
            "password1": "Str0ng-pass!", "password2": "Str0ng-pass!"})
        self.assertTrue(User.objects.get(email="rima@example.com").profile.phone)
        self.client.post(reverse("accounts:password_reset"), {"email": "rima@example.com"})
        self.assertIn("/account/password-reset/", mail.outbox[0].body)


class CreateAdminTests(TestCase):
    def run_command(self, *answers):
        from io import StringIO
        from unittest.mock import patch

        from django.core.management import call_command
        with patch("builtins.input", side_effect=answers):
            call_command("create_admin", stdout=StringIO())

    def test_existing_customer_is_upgraded_only_after_yes(self):
        from apps.accounts.models import User
        user = User.objects.create_user(email="owner@example.com", password="Long-pass-123")
        self.run_command("owner@example.com", "no")
        user.refresh_from_db()
        self.assertFalse(user.is_superuser)
        self.run_command("Owner@example.com", "yes")
        user.refresh_from_db()
        self.assertTrue(user.is_superuser and user.is_staff and user.check_password("Long-pass-123"))
