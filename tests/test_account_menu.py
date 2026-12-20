"""Account & Lists dropdown next to Cart, the Help Center, and that every menu link shows only the
signed-in customer's own data. Run with: python manage.py test tests.test_account_menu"""
import re

from django.test import Client
from django.urls import reverse

from apps.accounts.models import User
from apps.cart.models import WishlistItem

from .test_admin_panel import LedgerTestCase

PASSWORD = "Shopper-pass-2026!"
ITEMS = ["My Profile", "My Orders", "My Wishlist", "Help Center", "Logout"]


def menu(html):
    """The Account & Lists panel only, so the rest of the page cannot make a test pass."""
    start = html.index('id="account-menu"')
    return html[start:html.index("</ul>", start) + 5] if "mk-acct__list" in html[start:start + 2000] else html[start:start + 2000]


def auth_links(html):
    """The signed-out Log In and Sign Up links in the header."""
    start = html.index('class="mk-auth"')
    return html[start:html.index("</div>", start)]


class AccountMenuTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.rina = User.objects.create_user("rina@example.com", PASSWORD, first_name="Rina", last_name="Akter")
        self.omar = User.objects.create_user("omar@example.com", PASSWORD, first_name="Omar")

    def signed_in(self, user):
        client = Client()
        client.force_login(user)
        return client

    def test_signed_in_menu_has_the_five_actions_in_order_next_to_cart(self):
        html = self.signed_in(self.rina).get(reverse("core:home")).content.decode()
        panel = menu(html)
        found = [label for label in re.findall(r"</svg>\s*([A-Z][A-Za-z ]+?)\s*</(?:a|button)>", panel)]
        self.assertEqual(found, ITEMS)
        self.assertIn(f'href="{reverse("accounts:profile")}"', panel)
        self.assertIn(f'href="{reverse("accounts:orders")}"', panel)
        self.assertIn(f'href="{reverse("cart:wishlist")}"', panel)
        self.assertIn(f'href="{reverse("core:help")}"', panel)
        self.assertNotIn('class="mk-auth"', html)
        self.assertIn("Hello, Rina", html)
        # Account, then Messages right beside it, then the bag
        messages = html.index(f'class="mk-tool" href="{reverse("marketplace:inbox")}"')
        self.assertLess(html.index("data-acct"), messages)
        self.assertLess(messages, html.index("mk-cart"))
        # Accessible disclosure button
        self.assertIn('aria-expanded="false" aria-controls="account-menu"', html)

    def test_logout_is_a_csrf_protected_post(self):
        html = self.signed_in(self.rina).get(reverse("core:home")).content.decode()
        form = re.search(r'<form method="post" action="([^"]+)">(.*?)</form>', menu(html), re.S)
        self.assertEqual(form.group(1), reverse("accounts:logout"))
        self.assertIn('name="csrfmiddlewaretoken"', form.group(2))
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.rina)
        self.assertEqual(strict.get(reverse("accounts:logout")).status_code, 405)    # a link cannot sign anyone out
        self.assertEqual(strict.post(reverse("accounts:logout")).status_code, 403)   # nor a forged form
        self.assertIn("_auth_user_id", strict.session)
        client = self.signed_in(self.rina)
        response = client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("core:home"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", client.session)

    def test_signed_out_menu_offers_sign_in_and_register_that_come_back(self):
        html = self.client.get(reverse("catalog:sale")).content.decode()
        links = auth_links(html)
        self.assertIn(f'href="{reverse("accounts:login")}?next=/sale/">Log In</a>', links)
        self.assertIn(f'href="{reverse("accounts:register")}?next=/sale/">Sign Up</a>', links)
        self.assertNotIn('id="account-menu"', html)
        self.assertNotIn(reverse("accounts:logout"), html)

    def test_return_address_is_encoded_and_left_out_on_account_pages(self):
        html = self.client.get(reverse("catalog:search") + "?q=usb&sort=new").content.decode()
        self.assertIn("?next=/search/%3Fq%3Dusb%26sort%3Dnew", auth_links(html))
        links = auth_links(self.client.get(reverse("accounts:register")).content.decode())
        self.assertIn(f'href="{reverse("accounts:login")}"', links)
        # On the account pages the address already being carried is kept, and an outside one never is.
        links = auth_links(self.client.get(reverse("accounts:register") + "?next=/cart/").content.decode())
        self.assertIn(f'href="{reverse("accounts:login")}?next=/cart/"', links)
        for name in ("accounts:login", "accounts:register"):
            self.assertNotContains(self.client.get(reverse(name) + "?next=https://evil.example/"), "evil.example")

    def test_menu_pages_show_only_the_customers_own_data(self):
        rina, omar = self.signed_in(self.rina), self.signed_in(self.omar)
        self.add(client=rina); self.checkout(client=rina)
        self.add(client=omar); self.checkout(client=omar, full_name="Omar Faruk", email="omar@example.com")
        rina_order = self.rina.orders.get()
        omar_order = self.omar.orders.get()
        WishlistItem.objects.create(user=self.omar, product=self.product)

        orders = rina.get(reverse("accounts:orders"))
        self.assertContains(orders, rina_order.number)
        self.assertNotContains(orders, omar_order.number)
        self.assertEqual(list(rina.get(reverse("cart:wishlist")).context["products"]), [])
        self.assertEqual(list(omar.get(reverse("cart:wishlist")).context["products"]), [self.product])
        profile = rina.get(reverse("accounts:profile")).content.decode()
        page = profile[profile.index("<main"):]  # the page itself, not the header menu
        self.assertIn("Email: <b>rina@example.com</b>", page)
        self.assertIn('value="Rina"', page)
        self.assertNotIn("omar@example.com", profile)

    def test_account_pages_need_sign_in(self):
        for name in ["accounts:profile", "accounts:orders"]:
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse("accounts:login") + "?next=" + reverse(name),
                                 fetch_redirect_response=False)


class HelpCenterTests(LedgerTestCase):
    def test_help_center_links_to_real_help_pages(self):
        page = self.client.get(reverse("core:help"))
        self.assertContains(page, "<h1", count=1)
        for name in ["orders:track", "core:delivery", "core:returns", "core:contact", "core:terms", "core:privacy"]:
            self.assertContains(page, f'href="{reverse(name)}"')
        self.assertContains(page, f'href="{reverse("accounts:password_reset")}"')
        self.assertNotContains(page, f'href="{reverse("accounts:orders")}"><')

    def test_signed_in_help_center_links_to_own_orders_and_footer_points_here(self):
        client = Client()
        client.force_login(User.objects.create_user("help@example.com", PASSWORD))
        page = client.get(reverse("core:help"))
        self.assertContains(page, "My orders")
        self.assertContains(page, f'<a href="{reverse("core:help")}">Help Center</a>')
