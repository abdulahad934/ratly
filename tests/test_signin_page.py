"""Customer Sign In page: layout, the password field, links, OAuth states and safe redirects.
Run with: python manage.py test tests.test_signin_page"""
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.core.site import clear as clear_site_cache, load_settings

from .test_admin_panel import LedgerTestCase

PASSWORD = "Shopper-pass-2026!"


@override_settings(GOOGLE_OAUTH={"client_id": "", "client_secret": ""})
class SignInPageTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.shopper = User.objects.create_user("shopper@example.com", PASSWORD, first_name="Rina")

    def page(self, query=""):
        return self.client.get(reverse("accounts:login") + query)

    def test_card_has_email_masked_password_eye_forgot_and_register(self):
        page = self.page("?next=/checkout/")
        self.assertContains(page, "<h1", count=1)
        self.assertContains(page, 'for="id_username">Email<')  # phone sign-in does not exist, so no phone label
        self.assertNotContains(page, "Phone number or email")
        self.assertContains(page, 'type="password" name="password"')
        self.assertContains(page, 'aria-label="Show password"')
        self.assertContains(page, 'aria-pressed="false"')
        self.assertContains(page, 'aria-controls="id_password"')
        self.assertContains(page, f'href="{reverse("accounts:password_reset")}">Forgot?</a>')
        self.assertContains(page, f'href="{reverse("accounts:register")}?next=/checkout/">Register</a>')
        self.assertContains(page, 'name="next" value="/checkout/"')
        self.assertContains(page, f'href="{reverse("dashboard:login")}">Staff sign in')
        self.assertContains(page, "js/signin.js")

    def test_providers_show_an_unavailable_state_without_credentials(self):
        page = self.page()
        self.assertContains(page, 'aria-label="Google sign-in is not available yet"')
        self.assertContains(page, 'aria-label="Facebook sign-in is not available yet"')
        self.assertContains(page, "Please use your email and password.")
        self.assertNotContains(page, reverse("accounts:google_start"))

    @override_settings(GOOGLE_OAUTH={"client_id": "id.apps.googleusercontent.com", "client_secret": "s"})
    def test_google_posts_to_the_existing_flow_when_configured(self):
        page = self.page("?next=/checkout/")
        self.assertContains(page, f'action="{reverse("accounts:google_start")}"')
        self.assertContains(page, 'name="mode" value="customer"')
        self.assertContains(page, 'aria-label="Facebook sign-in is not available yet"')  # not on this branch

    def test_email_and_password_sign_in_returns_to_checkout(self):
        response = self.client.post(reverse("accounts:login"),
                                    {"username": " Shopper@Example.com ", "password": PASSWORD, "next": "/checkout/"})
        self.assertRedirects(response, "/checkout/", fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.shopper.pk)

    def test_outside_addresses_are_never_followed(self):
        response = self.client.post(reverse("accounts:login"), {"username": "shopper@example.com", "password": PASSWORD,
                                                                "next": "https://evil.example/"})
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)

    def test_wrong_password_shows_an_error_and_keeps_the_email(self):
        page = self.client.post(reverse("accounts:login"), {"username": "shopper@example.com", "password": "nope"})
        self.assertContains(page, 'class="signin__error" role="alert"')
        self.assertContains(page, 'value="shopper@example.com"')
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_customer_gets_no_staff_rights(self):
        self.client.post(reverse("accounts:login"), {"username": "shopper@example.com", "password": PASSWORD})
        self.assertNotEqual(self.client.get(reverse("dashboard:overview")).status_code, 200)

    def test_brand_name_falls_back_to_store(self):
        site = load_settings()
        site.brand_name = ""
        site.save()
        clear_site_cache()
        self.assertContains(self.page(), "from Store, and follow your orders")

    def test_sign_in_messages_show_once_inside_the_card(self):
        start = reverse("accounts:google_start")
        page = self.client.post(start, {"mode": "customer"}, follow=True)  # Google not configured here
        self.assertContains(page, 'class="signin__message signin__message--error"', count=1)
        self.assertContains(page, "Google sign-in is not set up yet", count=1)
