"""Add to Cart for guests, then Log In, Sign Up or Google: the same cart opens, merged once. Also Google One Tap.
Run with: python manage.py test tests.test_auth_cart"""
import time
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import AnonymousUser
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse
from joserfc import jwt

from apps.accounts.models import GoogleAccount, User
from apps.cart.models import Cart, CartItem
from apps.cart.services import merge_guest_data
from apps.dashboard.models import LoginEvent

from .test_google import CLIENT_ID, KEY, OTHER_KEY, GoogleTestCase

PASSWORD = "Shopper-pass-2026!"
FETCH = {"HTTP_X_REQUESTED_WITH": "fetch"}


class AuthCartTestCase(GoogleTestCase):
    def setUp(self):
        super().setUp()
        self.shopper = User.objects.create_user("shopper@example.com", PASSWORD, first_name="Rina")
        self.cart, self.login, self.signup = (reverse(n) for n in ("cart:detail", "accounts:login", "accounts:register"))
        self.to_login = f"{self.login}?next={self.cart}"

    def press(self, client=None, quantity=1, token="", variant=None):
        return (client or self.client).post(reverse("cart:add"), {
            "variant": (variant or self.variant).pk, "quantity": quantity, "add_token": token}, **FETCH).json()

    def lines(self, user=None):
        return {i.variant_id: i.quantity for i in CartItem.objects.filter(cart__user=user)}

    def sign_in(self, client=None, password=PASSWORD):
        return (client or self.client).post(self.login, {
            "username": "shopper@example.com", "password": password, "next": self.cart})


class GuestCartTests(AuthCartTestCase):
    def test_guest_item_is_saved_then_sent_to_log_in(self):
        data = self.press(quantity=2)
        self.assertEqual((data["ok"], data["count"]), (True, 2))
        url = urlparse(data["redirect"])
        self.assertEqual((url.path, parse_qs(url.query)), (self.login, {"next": [self.cart]}))
        self.assertEqual(self.lines(), {self.variant.pk: 2})
        page = self.client.get(data["redirect"])
        self.assertContains(page, "Your cart is saved</b> (2 items)")
        self.assertContains(page, f'href="{self.signup}?next={self.cart}">Sign Up</a>')
        self.assertContains(page, "Continue with Google")
        page = self.client.get(f"{self.signup}?next={self.cart}")
        self.assertContains(page, "Your cart is saved")
        self.assertContains(page, f'href="{self.login}?next={self.cart}">Log In</a>')
        self.assertContains(page, "Continue with Google")

    def test_without_javascript_the_guest_takes_the_same_path(self):
        response = self.client.post(reverse("cart:add"), {"variant": self.variant.pk, "quantity": 1})
        self.assertEqual(parse_qs(urlparse(response["Location"]).query), {"next": [self.cart]})
        self.assertEqual(self.lines(), {self.variant.pk: 1})

    def test_nothing_unsellable_is_saved_and_the_guest_stays(self):
        self.variant.inventory.quantity = 0
        self.variant.inventory.save()
        data = self.press()
        self.assertFalse(data["ok"])
        self.assertIn("out of stock", data["message"])
        self.assertNotIn("redirect", data)
        data = self.client.post(reverse("cart:add"), {"variant": "", "quantity": 1}, **FETCH).json()
        self.assertFalse(data["ok"])
        self.assertFalse(CartItem.objects.exists())

    def test_log_in_opens_the_cart_with_the_item_in_the_account(self):
        self.press(quantity=2)
        self.assertRedirects(self.sign_in(), self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 2})
        self.assertFalse(Cart.objects.filter(user=None).exists())
        self.assertContains(self.client.get(self.cart), self.product.name)

    def test_wrong_password_keeps_the_cart_and_the_way_back(self):
        self.press()
        page = self.sign_in(password="nope")
        self.assertContains(page, f'name="next" value="{self.cart}"')
        self.assertContains(page, "Your cart is saved")
        self.assertEqual(self.lines(), {self.variant.pk: 1})

    def test_sign_up_opens_the_cart_with_the_item(self):
        self.press()
        response = self.client.post(self.signup, {
            "first_name": "Mim", "email": "mim@example.com", "phone": "01712345678", "password1": PASSWORD,
            "password2": PASSWORD, "next": self.cart})
        self.assertRedirects(response, self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(User.objects.get(email="mim@example.com")), {self.variant.pk: 1})

    def test_account_cart_is_kept_and_guest_items_merge_once(self):
        mine = Client()
        mine.force_login(self.shopper)
        self.press(mine)
        self.press(quantity=2)
        guest_session = dict(self.client.session)
        self.sign_in()
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 3})
        # A second request that started with the same guest session (double click, repeated callback) adds nothing.
        request = RequestFactory().get("/")
        request.session, request.user = {"cart_id": guest_session["cart_id"]}, AnonymousUser()
        merge_guest_data(request, self.shopper)
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 3})
        self.client.post(reverse("accounts:logout"))
        self.sign_in()
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 3})

    def test_merging_never_passes_the_stock_and_says_so(self):
        self.variant.inventory.quantity = 3
        self.variant.inventory.save()
        mine = Client()
        mine.force_login(self.shopper)
        self.press(mine, quantity=2)
        self.press(quantity=2)
        page = self.client.post(self.login, {"username": "shopper@example.com", "password": PASSWORD,
                                             "next": self.cart}, follow=True)
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 3})
        self.assertContains(page, "You can have at most 3 of this item")

    def test_the_same_press_sent_twice_adds_once(self):
        self.press(token="press-1")
        again = self.press(token="press-1")
        self.assertIn("redirect", again)
        self.assertEqual(self.lines(), {self.variant.pk: 1})
        self.press(token="press-2")  # a new press is a new item
        self.assertEqual(self.lines(), {self.variant.pk: 2})
        CartItem.objects.all().delete()
        self.press(token="press-1")  # removed in the meantime: the customer wants it back
        self.assertEqual(self.lines(), {self.variant.pk: 1})

    def test_a_guest_token_does_not_block_adding_after_sign_in(self):
        self.press(token="press-1")
        self.sign_in()
        self.press(token="press-1")
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 2})

    def test_signed_in_customer_stays_on_the_page(self):
        self.client.force_login(self.shopper)
        data = self.press()
        self.assertEqual((data["ok"], data["count"]), (True, 1))
        self.assertNotIn("redirect", data)

    def test_signed_in_customer_skips_log_in_and_sign_up(self):
        self.client.force_login(self.shopper)
        for page in (self.login, self.signup):
            self.assertRedirects(self.client.get(f"{page}?next={self.cart}"), self.cart, fetch_redirect_response=False)
            self.assertRedirects(self.client.get(f"{page}?next=https://evil.example/"), reverse("accounts:dashboard"),
                                 fetch_redirect_response=False)


class GoogleCartTests(AuthCartTestCase):
    def test_new_and_returning_google_customers_open_the_saved_cart(self):
        self.press()
        self.assertRedirects(self.google(self.client, next=self.cart), self.cart, fetch_redirect_response=False)
        user = User.objects.get(email="nadia@gmail.com")
        self.assertEqual(self.lines(user), {self.variant.pk: 1})
        other = Client()
        self.press(other)
        self.assertRedirects(self.google(other, next=self.cart), self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(user), {self.variant.pk: 2})

    def test_a_token_issued_for_another_website_is_refused(self):
        self.google(self.client, aud="another-site.apps.googleusercontent.com")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(GoogleAccount.objects.exists())

    def test_the_callback_loaded_twice_changes_nothing(self):
        self.press()
        self.google(self.client, next=self.cart)
        again = self.client.get(reverse("accounts:google_callback"), {"code": "one-time", "state": "used"})
        self.assertRedirects(again, self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(User.objects.get(email="nadia@gmail.com")), {self.variant.pk: 1})

    def test_cancel_failure_and_unlinked_account_keep_cart_and_return_address(self):
        self.press()
        self.client.post(reverse("accounts:google_start"), {"mode": "customer", "next": self.cart})
        response = self.client.get(reverse("accounts:google_callback"), {"error": "access_denied"})
        self.assertEqual(parse_qs(urlparse(response["Location"]).query), {"next": [self.cart]})
        self.assertContains(self.client.get(response["Location"]), "Google sign-in was cancelled.")
        response = self.google(self.client, next=self.cart, state="forged")
        self.assertEqual(parse_qs(urlparse(response["Location"]).query), {"next": [self.cart]})
        response = self.google(self.client, next=self.cart, email="shopper@example.com", sub="55")
        self.assertEqual(parse_qs(urlparse(response["Location"]).query),
                         {"next": [self.cart], "email": ["shopper@example.com"]})
        self.assertFalse(GoogleAccount.objects.exists())  # same email is not enough to link
        self.assertEqual(self.lines(), {self.variant.pk: 1})
        self.assertRedirects(self.sign_in(), self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 1})


class OneTapTests(AuthCartTestCase):
    def returning(self):
        """A browser whose customer used Google here and whose session has since ended."""
        self.google(self.client)
        self.client.cookies.pop("sessionid")
        return GoogleAccount.objects.get().user

    def tap(self, nonce, key=KEY, **claims):
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "azp": CLIENT_ID, "iat": now,
                  "exp": now + 600, "nonce": nonce, **self.person(), **claims}
        token = jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, key)
        return self.client.post(reverse("accounts:google_one_tap"), {"credential": token, "next": self.cart})

    def test_shown_only_to_returning_customers_who_did_not_log_out(self):
        page = self.client.get(self.to_login)
        self.assertNotContains(page, "data-one-tap")
        self.assertNotIn("accounts.google.com", page["Content-Security-Policy"])
        self.returning()
        for url in (self.to_login, f"{self.signup}?next={self.cart}"):
            page = self.client.get(url)
            self.assertContains(page, "data-one-tap")
            self.assertContains(page, f'data-client="{CLIENT_ID}"')
            self.assertNotContains(page, "test-secret")
            self.assertIn("script-src 'self' https://accounts.google.com/gsi/client;", page["Content-Security-Policy"])
            self.assertEqual(page["Cross-Origin-Opener-Policy"], "same-origin-allow-popups")
        self.assertNotIn("accounts.google.com", self.client.get(reverse("core:home"))["Content-Security-Policy"])
        with override_settings(GOOGLE_OAUTH={"client_id": "", "client_secret": ""}):
            self.assertNotContains(self.client.get(self.to_login), "data-one-tap")
        self.google(self.client)
        self.client.post(reverse("accounts:logout"))
        page = self.client.get(self.to_login)
        self.assertNotContains(page, "data-one-tap")
        self.assertContains(page, "Continue with Google")  # the button stays
        self.google(self.client)  # using the button again lifts the pause
        self.assertEqual(self.client.cookies["g_paused"].value, "")

    def test_a_verified_token_signs_in_and_opens_the_cart(self):
        user = self.returning()
        self.press()
        self.client.get(self.to_login)
        nonce = self.client.session["google_tap_nonce"]
        self.assertRedirects(self.tap(nonce), self.cart, fetch_redirect_response=False)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))
        self.assertRedirects(self.tap(nonce), self.cart, fetch_redirect_response=False)  # sent twice
        self.assertEqual(self.lines(user), {self.variant.pk: 1})

    def test_forged_replayed_expired_and_foreign_tokens_are_refused(self):
        self.returning()
        self.press()
        bad = [dict(key=OTHER_KEY), dict(nonce="other"), dict(aud="someone-else"), dict(iss="https://evil.example"),
               dict(exp=int(time.time()) - 3600), dict(email_verified=False)]
        for case in bad:
            self.client.get(self.to_login)
            nonce = self.client.session["google_tap_nonce"]
            response = self.tap(case.pop("nonce", nonce), **case)
            self.assertEqual(parse_qs(urlparse(response["Location"]).query), {"next": [self.cart]}, case)
            self.assertNotIn("_auth_user_id", self.client.session, case)
        self.assertEqual(self.lines(), {self.variant.pk: 1})
        self.tap("")  # no page was opened first, so there is no nonce to match
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(LoginEvent.objects.filter(success=False, detail__startswith="Google").count(), 7)

    def test_needs_the_csrf_token_and_never_opens_a_staff_account(self):
        strict = Client(enforce_csrf_checks=True)
        self.assertEqual(strict.post(reverse("accounts:google_one_tap"), {"credential": "x"}).status_code, 403)
        self.returning()
        User.objects.filter(email="nadia@gmail.com").update(is_staff=True)
        self.client.get(self.to_login)
        self.tap(self.client.session["google_tap_nonce"])
        self.assertNotIn("_auth_user_id", self.client.session)
