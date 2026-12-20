"""The Log In / Sign Up popup: SMS codes (against a fake gateway), email login, Google and Facebook returning
to the popup, and the guest cart. Run with: python manage.py test tests.test_auth_popup"""
import re
from datetime import timedelta
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts import phone as phone_views
from apps.accounts import popup as popup_notices
from apps.accounts.models import CustomerProfile, PhoneAccount, PhoneCode, User
from apps.cart.models import Cart
from apps.cart.services import merge_guest_data
from apps.dashboard.models import LoginEvent

from .test_auth_cart import FETCH, PASSWORD, AuthCartTestCase

SMS = {"api_url": "https://sms.example/api", "api_key": "k", "sender_id": "AVENZO", "code_daily_limit": 300}
NUMBER = "01712345678"


@override_settings(SMS=SMS)
class PopupTestCase(AuthCartTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.sent, self.gateway_ok = [], True
        patcher = patch("apps.marketing.sms.requests.post", side_effect=self.gateway)
        patcher.start()
        self.addCleanup(patcher.stop)

    def gateway(self, url, timeout, data):
        self.sent.append(data)
        answer = {"response_code": 202, "success_message": "ok"} if self.gateway_ok else {"response_code": 1007}
        return MagicMock(ok=True, json=lambda: answer)

    @property
    def code(self):
        return re.search(r"\b\d{6}\b", self.sent[-1]["message"])[0]

    def ask(self, number="1712345678", purpose="signup", consent="on", client=None):
        data = {"phone": number, "purpose": purpose, "next": self.cart, **({"consent": consent} if consent else {})}
        return (client or self.client).post(reverse("accounts:phone_send"), data, **FETCH)

    def enter(self, code, client=None):
        return (client or self.client).post(reverse("accounts:phone_verify"), {"code": code, "next": self.cart}, **FETCH)

    def later(self, seconds):
        for row in PhoneCode.objects.all():
            PhoneCode.objects.filter(pk=row.pk).update(created_at=row.created_at - timedelta(seconds=seconds))

    def customer(self, number=NUMBER, **extra):
        user = User.objects.create_user(extra.pop("email", None) or "phone@example.com", PASSWORD, **extra)
        PhoneAccount.objects.create(user=user, phone=number)
        return user

    def uid(self, client=None):
        return (client or self.client).session.get("_auth_user_id")


class SmsCodeTests(PopupTestCase):
    def test_sign_up_with_a_number_opens_the_saved_cart(self):
        self.press(quantity=2)
        answer = self.ask("১৭১২-৩৪৫৬৭৮").json()  # Bengali digits after the fixed +880
        self.assertTrue(answer["ok"])
        self.assertNotIn(self.code, str(answer))
        self.assertEqual(self.sent[0]["message"], f"Your verification code is {self.code}.")  # no shop name
        self.assertEqual((self.sent[0]["number"], self.sent[0]["senderid"]), ("88" + NUMBER, "AVENZO"))
        row = PhoneCode.objects.get()
        self.assertNotIn(self.code, row.code_hash)
        bengali = self.code.translate(str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯"))
        self.assertEqual(self.enter(bengali).json(), {"ok": True, "redirect": self.cart})
        user = PhoneAccount.objects.get(phone=NUMBER).user
        self.assertEqual(self.uid(), str(user.pk))
        self.assertEqual((user.email, user.is_staff, user.has_usable_password()), ("", False, False))
        self.assertIsNotNone(user.phone_account.terms_accepted_at)
        self.assertEqual(user.profile.phone, NUMBER)
        self.assertEqual(self.lines(user), {self.variant.pk: 2})
        self.assertFalse(Cart.objects.filter(user=None).exists())
        self.assertEqual(LoginEvent.objects.order_by("-id").first().detail, "SMS code")
        for name in ("accounts:dashboard", "accounts:profile", "cart:detail", "orders:checkout"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("accounts:password")).status_code, 302)
        admin = Client()
        admin.force_login(self.admin)
        self.assertContains(admin.get(reverse("dashboard:customers")), NUMBER)
        self.assertContains(admin.get(reverse("dashboard:customer", args=[user.pk])), NUMBER)

    def test_two_customers_without_an_email(self):
        for number in ("1712345678", "1812345678"):
            client = Client()
            self.ask(number, client=client)
            self.enter(self.code, client)
        self.assertEqual(PhoneAccount.objects.count(), 2)
        self.assertEqual(User.objects.filter(email=None).count(), 2)

    def test_number_forms_and_wrong_numbers(self):
        for good in ("1712345678", "01712345678", "+880 1712-345678", "8801712345678", "০১৭১২৩৪৫৬৭৮"):
            self.assertEqual(phone_views.read_phone(good), NUMBER, good)
        for bad in ("", "12345", "1212345678", "17123456789", "abc"):
            response = self.ask(bad)
            self.assertEqual((response.status_code, response.json()["field"]), (400, "phone"), bad)
        self.assertEqual(self.sent, [])

    def test_sign_up_needs_consent(self):
        answer = self.ask(consent="").json()
        self.assertEqual((answer["ok"], answer["field"]), (False, "consent"))
        self.assertEqual(self.sent, [])

    def test_log_in_for_a_verified_number_and_sign_up_never_makes_a_second_account(self):
        user = self.customer()
        for purpose in ("login", "signup"):
            client = Client()
            self.ask(purpose=purpose, client=client)
            self.enter(self.code, client)
            self.assertEqual(self.uid(client), str(user.pk))
            self.later(61)
        self.assertEqual(PhoneAccount.objects.count(), 1)

    def test_a_contact_number_in_a_profile_opens_nothing(self):
        CustomerProfile.objects.create(user=self.shopper, phone=NUMBER)
        self.ask(purpose="login", consent="")
        answer = self.enter(self.code).json()
        self.assertTrue(answer["signup"])
        self.assertIsNone(self.uid())
        # The number is proven, so accepting the terms is enough: no second SMS.
        self.assertIn("field", self.ask(consent="").json())
        self.assertEqual(self.ask().json(), {"ok": True, "redirect": self.cart})
        self.assertEqual(len(self.sent), 1)
        self.assertNotEqual(self.uid(), str(self.shopper.pk))
        # ...but only for that number
        other = Client()
        self.assertFalse("redirect" in self.ask("1912345678", client=other).json())

    def test_wrong_codes_run_out(self):
        self.ask()
        right = self.code
        wrong = "000000" if right != "000000" else "111111"
        for left in (4, 3, 2, 1):
            self.assertIn(f"You have {left} ", self.enter(wrong).json()["message"])
        self.assertTrue(self.enter(wrong).json()["resend"])
        self.assertFalse(self.enter(right).json()["ok"])
        self.assertIsNone(self.uid())

    def test_a_code_expires_works_once_and_only_in_its_own_browser(self):
        self.ask()
        self.assertFalse(self.enter(self.code, Client()).json()["ok"])  # another browser
        PhoneCode.objects.update(expires_at=timezone.now())
        self.assertTrue(self.enter(self.code).json()["resend"])
        self.later(61)
        old = self.code
        self.ask()
        if old != self.code:
            self.assertFalse(self.enter(old).json()["ok"])  # a new code cancels the old one
        self.assertTrue(self.enter(self.code).json()["ok"])
        self.client.post(reverse("accounts:logout"))
        self.assertFalse(self.enter(self.code).json()["ok"])

    def test_resend_and_sending_limits(self):
        self.ask()
        again = self.ask()
        self.assertEqual(again.status_code, 429)
        self.assertGreater(again.json()["wait"], 50)
        for _ in range(4):
            self.later(61)
            self.assertEqual(self.ask().status_code, 200)
        self.later(61)
        self.assertEqual(self.ask().status_code, 429)  # five an hour for one number
        self.assertEqual(len(self.sent), 5)
        for n in range(20):
            self.ask(f"18{n:08d}", client=Client())
        self.assertEqual(len(self.sent), 15)           # fifteen an hour from one address
        with self.settings(SMS={**SMS, "code_daily_limit": 15}):
            PhoneCode.objects.update(ip="10.0.0.9")
            self.assertEqual(self.ask("1912345678", client=Client()).status_code, 429)  # the whole shop

    def test_gateway_failure_and_missing_settings(self):
        self.gateway_ok = False
        self.assertEqual(self.ask().status_code, 502)
        self.assertFalse(self.enter(self.code).json()["ok"])
        self.assertContains(self.client.get(reverse("core:home")), "Send code by SMS</button>")
        with self.settings(SMS={**SMS, "api_key": ""}):
            response = self.ask("1812345678")
            self.assertEqual((response.status_code, response.json()["message"]), (503, phone_views.NOT_READY))
            self.assertContains(self.client.get(reverse("core:home")), "SMS codes are not available right now.")
        self.assertEqual(len(self.sent), 1)

    def test_staff_blocked_and_forged_requests_are_refused(self):
        for number, extra in (("01711111111", {"is_staff": True, "email": "s@example.com"}),
                              ("01722222222", {"is_active": False, "email": "b@example.com"})):
            self.customer(number, **extra)
            self.ask(number, purpose="login", client=self.client)
            self.assertEqual(self.enter(self.code).status_code, 403)
            self.assertIsNone(self.uid())
        strict = Client(enforce_csrf_checks=True)
        self.assertEqual(strict.post(reverse("accounts:phone_send"), {"phone": NUMBER}).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:phone_send")).status_code, 405)

    def test_merges_into_the_account_cart_once(self):
        user = self.customer()
        mine = Client()
        mine.force_login(user)
        self.press(mine)
        self.press(quantity=2)
        guest = self.client.session["cart_id"]
        self.ask(purpose="login")
        self.enter(self.code)
        self.assertEqual(self.lines(user), {self.variant.pk: 3})
        self.assertEqual(self.enter(self.code).json()["redirect"], self.cart)  # sent twice
        request = RequestFactory().get("/")
        request.session, request.user = {"cart_id": guest}, AnonymousUser()
        merge_guest_data(request, user)
        self.assertEqual(self.lines(user), {self.variant.pk: 3})


class PopupPageTests(PopupTestCase):
    def test_popup_is_in_english_only(self):
        """No Bengali letters in the popup (ready or not set up), its script or any server message."""
        letters = re.compile("[\u0980-\u09f1\u0964]")
        def popup():
            return re.search(r'<dialog class="auth-pop".*?</dialog>', self.client.get("/").content.decode(), re.S)[0]
        ready = popup()
        with self.settings(SMS={**SMS, "api_key": ""}, GOOGLE_OAUTH={"client_id": "", "client_secret": ""}):
            off = popup()
        self.assertIn("Google and Facebook are not available right now.", off)
        for page in (ready, off):
            self.assertIsNone(letters.search(page))
            self.assertIn('tabindex="-1">Log In</h2>', page)
            self.assertIn('tabindex="-1">Sign Up</h2>', page)
        script = (settings.BASE_DIR / "static/js/auth-popup.js").read_text(encoding="utf-8")
        texts = [script, *popup_notices.NOTICES.values(), *popup_notices.PROVIDERS.values()]
        texts += [v for v in vars(phone_views).values() if isinstance(v, str)]
        for answer in (self.ask("12"), self.ask(consent=""), self.ask(), self.ask(), self.enter("1"),
                       self.enter("000000" if self.code != "000000" else "111111"),
                       self.client.post(self.login, {"username": "a@example.com", "password": "x"}, **FETCH)):
            texts.append(answer.json().get("message", ""))
        self.assertEqual([t for t in texts if letters.search(t)], [])

    def test_on_shop_pages_for_guests_only(self):
        page = self.client.get(reverse("core:home"))
        for text in ('id="auth-popup"', "Continue with Google", "Continue with Facebook", "Terms of Use",
                     "Privacy Policy", "Already have an account?", 'data-auth-open="login"', 'data-auth-open="signup"', "+880"):
            self.assertContains(page, text)
        self.assertRegex(page.content.decode(), r'type="checkbox" name="consent" aria-describedby="[^"]+">')  # unchecked
        self.assertNotContains(self.client.get(self.login), 'id="auth-popup"')
        self.assertFalse(self.client.get(reverse("accounts:session")).json()["signed_in"])
        self.client.force_login(self.shopper)
        self.assertNotContains(self.client.get(reverse("core:home")), 'id="auth-popup"')
        self.assertTrue(self.client.get(reverse("accounts:session")).json()["signed_in"])

    def test_email_login_answers_in_the_popup_and_opens_the_cart(self):
        self.press()
        def post(**data):
            return self.client.post(self.login, {"next": self.cart, **data}, **FETCH)
        wrong = post(username="shopper@example.com", password="nope")
        self.assertEqual((wrong.status_code, wrong.json()["message"]), (400, "The email or password is not correct."))
        self.assertIn("Enter both", post(username="").json()["message"])
        self.assertEqual(self.lines(), {self.variant.pk: 1})
        self.assertEqual(post(username="shopper@example.com", password=PASSWORD).json(),
                         {"ok": True, "redirect": self.cart})
        self.assertEqual(self.lines(self.shopper), {self.variant.pk: 1})

    def test_google_cancelled_or_refused_returns_to_the_same_page_and_popup(self):
        self.press()
        start = {"mode": "customer", "next": self.cart, "popup_back": "/sale/?page=1"}
        self.client.post(reverse("accounts:google_start"), start)
        response = self.client.get(reverse("accounts:google_callback"), {"error": "access_denied"})
        self.assertRedirects(response, "/sale/?page=1", fetch_redirect_response=False)
        page = self.client.get("/sale/?page=1")
        self.assertContains(page, "Google log in was cancelled.")
        self.assertContains(page, "was cancelled", count=1)  # the full page's own message is not shown as well
        self.assertContains(page, f'data-open-now data-next="{self.cart}"')
        self.assertNotContains(self.client.get("/sale/"), "data-open-now")  # shown once
        begin = self.client.post(reverse("accounts:google_start"), start)
        query = parse_qs(urlparse(begin["Location"]).query)
        self.fake.nonce, self.fake.claims = query["nonce"][0], self.person(email="shopper@example.com")
        response = self.client.get(reverse("accounts:google_callback"), {"code": "x", "state": query["state"][0]})
        self.assertRedirects(response, "/sale/?page=1", fetch_redirect_response=False)
        self.assertContains(self.client.get("/sale/"), "An account for shopper@example.com already exists.")
        begin = self.client.post(reverse("accounts:google_start"), start)
        query = parse_qs(urlparse(begin["Location"]).query)
        self.fake.nonce, self.fake.claims = query["nonce"][0], self.person()
        response = self.client.get(reverse("accounts:google_callback"), {"code": "x", "state": query["state"][0]})
        self.assertRedirects(response, self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(User.objects.get(email="nadia@gmail.com")), {self.variant.pk: 1})

    def test_outside_return_pages_are_ignored(self):
        for back in ("https://evil.example/", "//evil.example/", "/account/login/"):
            self.client.post(reverse("accounts:google_start"), {"mode": "customer", "popup_back": back})
            response = self.client.get(reverse("accounts:google_callback"), {"error": "access_denied"})
            self.assertEqual(urlparse(response["Location"]).path, self.login)
            self.assertNotIn("evil", response["Location"])

    @override_settings(FACEBOOK_OAUTH={"client_id": "fb", "client_secret": "s", "version": "v21.0"})
    def test_facebook_cancel_and_success(self):
        self.press()
        start = reverse("accounts:social_start", args=["facebook"])
        back = reverse("accounts:social_callback", args=["facebook"])
        data = {"mode": "customer", "next": self.cart, "popup_back": "/"}
        self.client.post(start, data)
        self.assertRedirects(self.client.get(back, {"error": "access_denied"}), "/", fetch_redirect_response=False)
        self.assertContains(self.client.get("/"), "Facebook log in was cancelled.")
        state = parse_qs(urlparse(self.client.post(start, data)["Location"]).query)["state"][0]
        profile = {"uid": "77", "email": "fb@example.com", "email_verified": True, "first_name": "Rafi", "last_name": ""}
        with patch("apps.accounts.social._exchange", return_value="t"), \
                patch.dict("apps.accounts.social.PROVIDERS", {"facebook": {
                    **__import__("apps.accounts.social", fromlist=["x"]).PROVIDERS["facebook"],
                    "profile": lambda token: profile}}):
            response = self.client.get(back, {"code": "c", "state": state})
        self.assertRedirects(response, self.cart, fetch_redirect_response=False)
        self.assertEqual(self.lines(User.objects.get(email="fb@example.com")), {self.variant.pk: 1})
