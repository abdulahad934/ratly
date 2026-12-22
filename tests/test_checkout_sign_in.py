"""Checkout and order placement need a signed-in customer; guests browse and fill the bag, then sign in and carry on
with the same items. Run with: python manage.py test tests.test_checkout_sign_in"""
from django.urls import reverse

from apps.cart.models import CartItem
from apps.orders.models import Order

from .shopper import signed_in
from .test_store import StoreTestCase

SIGN_IN = f"{reverse('accounts:login')}?next=%2Fcheckout%2F"
DETAILS = {"full_name": "Test Customer", "phone": "+880 1712-345678", "email": "c@example.com", "address": "House 1",
           "area": "Gulshan", "district": "Dhaka", "payment_method": "cod"}


class CheckoutSignInTests(StoreTestCase):
    def test_guests_browse_and_fill_the_bag(self):
        self.assertEqual(self.client.get(self.product.get_absolute_url()).status_code, 200)
        self.add(2)
        self.assertEqual(CartItem.objects.get().quantity, 2)
        page = self.client.get(reverse("cart:detail")).content.decode()
        self.assertIn('data-auth-open="login" data-auth-next="/checkout/"', page)  # Checkout opens Log In first

    def test_a_guest_cannot_open_checkout_or_submit_an_order(self):
        self.add(2)
        self.assertRedirects(self.client.get(reverse("orders:checkout")), SIGN_IN, fetch_redirect_response=False)
        response = self.client.post(reverse("orders:checkout"), {**DETAILS, "expected_goods": "2000"})
        self.assertRedirects(response, SIGN_IN, fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())
        self.assertEqual(self.stock, 5)  # nothing reserved
        self.assertEqual(CartItem.objects.get().quantity, 2)  # the bag is kept

    def test_guest_buy_now_keeps_the_item_then_sign_in_resumes_it(self):
        response = self.client.post(reverse("cart:add"), {"variant": self.variant.pk, "quantity": 3, "buy_now": "1"},
                                    HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(response.json()["redirect"], SIGN_IN)
        self.assertFalse(Order.objects.exists())
        user = signed_in(self.client)
        item = CartItem.objects.get()
        self.assertEqual((item.cart.user, item.variant, item.quantity), (user, self.variant, 3))  # same pair, same count
        self.assertContains(self.client.get(reverse("orders:checkout")), "Silk Dress")
        self.assertFalse(Order.objects.exists())  # nothing is ordered until the customer confirms
        self.client.post(reverse("orders:checkout"), {**DETAILS, "expected_goods": "3000"})
        order = Order.objects.get()
        self.assertEqual((order.user, order.items.get().quantity, order.items.get().variant), (user, 3, self.variant))
        self.assertEqual(self.stock, 2)

    def test_stock_and_price_are_checked_again_when_checkout_resumes(self):
        self.add(3)
        signed_in(self.client)
        self.set_stock(1)  # sold meanwhile (signing in already caps the bag to the stock then; this is later)
        response = self.client.get(reverse("orders:checkout"), follow=True)
        self.assertRedirects(response, reverse("cart:detail"))
        self.assertContains(response, "Only 1 of")
        self.set_stock(5)
        self.product.price = 1200
        self.product.save()
        response = self.client.post(reverse("orders:checkout"), {**DETAILS, "expected_goods": "3000"}, follow=True)
        self.assertContains(response, "Prices in your bag have changed")
        self.assertFalse(Order.objects.exists())
        self.assertEqual(self.client.get(reverse("orders:checkout")).context["prices"]["goods"], 3600)

    def test_signed_in_bag_checkout_is_a_plain_link(self):
        signed_in(self.client)
        self.add()
        page = self.client.get(reverse("cart:detail")).content.decode()
        self.assertNotIn('data-auth-next="/checkout/"', page)
