"""The Render preview setup: preview mode, DATABASE_URL, admin from environment variables, demo snapshot."""
import io
import os
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.catalog.models import Product
from apps.orders.models import Order
from config.settings import _database_url

from .test_admin_panel import LedgerTestCase


class DatabaseUrlTests(LedgerTestCase):
    def test_render_style_addresses(self):
        db = _database_url("postgresql://shop:p%40ss%2Fword@dpg-abc123-a/shop")
        self.assertEqual((db["USER"], db["PASSWORD"], db["HOST"], db["PORT"], db["NAME"]),
                         ("shop", "p@ss/word", "dpg-abc123-a", "5432", "shop"))
        db = _database_url("postgres://u:p@host.example.com:6543/db?sslmode=require")
        self.assertEqual((db["PORT"], db["OPTIONS"]), ("6543", {"sslmode": "require"}))
        with self.assertRaises(Exception):
            _database_url("mysql://u:p@h/db")


@override_settings(PREVIEW_MODE=True)
class PreviewModeTests(LedgerTestCase):
    def test_banner_noindex_and_robots(self):
        response = self.client.get("/")
        self.assertContains(response, "Preview website")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.client.get("/robots.txt").content.decode().strip(), "User-agent: *\nDisallow: /")

    def test_no_orders_or_payments(self):
        self.add()
        self.assertEqual(self.client.get(reverse("orders:checkout")).status_code, 200)  # the page can be seen
        response = self.client.post(reverse("orders:checkout"), {
            "name": "Test", "phone": "01712345678", "email": "t@example.com", "district": "Dhaka",
            "area": "Gulshan", "address": "House 1", "payment_method": "cod", "delivery": "inside"})
        self.assertRedirects(response, reverse("cart:detail"), fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())
        response = self.client.get("/payments/callback/ANY/?status=success")
        self.assertEqual(response.status_code, 302)

    def test_dashboard_still_works_with_banner(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:overview")), "Preview website")


class PreviewSettingsTests(LedgerTestCase):
    def test_preview_switches_payment_and_courier_keys_off(self):
        import importlib

        import config.settings as conf
        with patch.dict(os.environ, {"PREVIEW_MODE": "True", "BKASH_APP_KEY": "k", "NAGAD_MERCHANT_ID": "m",
                                     "REDX_API_TOKEN": "t", "SMS_API_KEY": "s"}):
            fresh = importlib.reload(conf)
            self.assertEqual((fresh.BKASH["app_key"], fresh.NAGAD["merchant_id"], fresh.COURIERS["redx"]["token"],
                              fresh.SMS["api_key"]), ("", "", "", ""))
        importlib.reload(conf)


class AdminFromEnvTests(LedgerTestCase):
    def test_creates_once_and_never_changes_an_existing_account(self):
        env = {"PREVIEW_ADMIN_EMAIL": "Owner@Example.com", "PREVIEW_ADMIN_PASSWORD": "a-Long-preview-pass-2026"}
        with patch.dict(os.environ, env):
            call_command("ensure_admin_from_env", verbosity=0)
        owner = User.objects.get(email="owner@example.com")
        self.assertTrue(owner.is_superuser and owner.is_staff)
        self.assertEqual(list(owner.groups.values_list("name", flat=True)), ["Super Admin"])
        with patch.dict(os.environ, {**env, "PREVIEW_ADMIN_PASSWORD": "another-Long-pass-2027"}):
            call_command("ensure_admin_from_env", verbosity=0)
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("a-Long-preview-pass-2026"))  # unchanged

    def test_existing_account_gets_full_access_back_and_password_only_on_request(self):
        customer = User.objects.create_user("bystander@example.com", "Cust0mer-pass!")
        owner = User.objects.create_user("owner@example.com", "Old-owner-pass-1", is_active=False)
        env = {"PREVIEW_ADMIN_EMAIL": "OWNER@example.com", "PREVIEW_ADMIN_PASSWORD": "New-owner-pass-2026"}
        with patch.dict(os.environ, env):
            call_command("ensure_admin_from_env", verbosity=0)
        owner.refresh_from_db()
        self.assertTrue(owner.is_active and owner.is_staff and owner.is_superuser)
        self.assertIn("Super Admin", owner.groups.values_list("name", flat=True))
        self.assertTrue(owner.check_password("Old-owner-pass-1"))  # no reset asked for
        with patch.dict(os.environ, {**env, "PREVIEW_ADMIN_RESET_PASSWORD": "true"}):
            call_command("ensure_admin_from_env", verbosity=0)
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("New-owner-pass-2026"))
        customer.refresh_from_db()
        self.assertFalse(customer.is_staff or customer.is_superuser)  # nobody else touched
        self.assertTrue(customer.check_password("Cust0mer-pass!"))
        response = self.client.post(reverse("dashboard:login"), {"username": "owner@example.com",
                                                                 "password": "New-owner-pass-2026"})
        self.assertRedirects(response, reverse("dashboard:overview"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 200)

    def test_weak_password_is_refused(self):
        out = io.StringIO()
        with patch.dict(os.environ, {"PREVIEW_ADMIN_EMAIL": "o@example.com", "PREVIEW_ADMIN_PASSWORD": "12345"}):
            call_command("ensure_admin_from_env", stdout=out)  # reported, but the deploy is not stopped
        self.assertIn("too weak", out.getvalue())
        self.assertFalse(User.objects.filter(email="o@example.com").exists())

    def test_deploy_log_proves_the_sign_in_and_never_shows_the_password(self):
        owner = User.objects.create_user("owner@example.com", "Old-owner-pass-1")
        env = {"PREVIEW_ADMIN_EMAIL": " Owner@Example.com\n", "PREVIEW_ADMIN_PASSWORD": "New-owner-pass-2026 \n",
               "RENDER_GIT_COMMIT": "8b1033fabcdef"}
        out = io.StringIO()
        with patch.dict(os.environ, env):
            call_command("ensure_admin_from_env", stdout=out)  # no reset asked for
        log = out.getvalue()
        self.assertIn("commit 8b1033f", log)
        self.assertIn("does NOT work", log)
        out = io.StringIO()
        with patch.dict(os.environ, {**env, "PREVIEW_ADMIN_RESET_PASSWORD": " TRUE "}):
            call_command("ensure_admin_from_env", stdout=out)
        log = out.getvalue()
        self.assertIn("Sign-in with PREVIEW_ADMIN_EMAIL and PREVIEW_ADMIN_PASSWORD: WORKS", log)
        self.assertIn("spaces or line breaks", log.lower())
        self.assertNotIn("New-owner-pass-2026", log)
        self.assertNotIn("owner@example.com", log)
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("New-owner-pass-2026"))  # typed without the pasted space
        self.assertEqual(User.objects.filter(email__iexact="owner@example.com").count(), 1)
        response = self.client.post(reverse("dashboard:login"), {"username": "Owner@Example.com",
                                                                 "password": "New-owner-pass-2026", "next": "/dashboard/"})
        self.assertRedirects(response, "/dashboard/", fetch_redirect_response=False)

    def test_weak_reset_password_is_reported_and_old_password_kept(self):
        owner = User.objects.create_user("owner@example.com", "Old-owner-pass-1")
        out = io.StringIO()
        with patch.dict(os.environ, {"PREVIEW_ADMIN_EMAIL": "owner@example.com", "PREVIEW_ADMIN_PASSWORD": "password",
                                     "PREVIEW_ADMIN_RESET_PASSWORD": "true"}):
            call_command("ensure_admin_from_env", stdout=out)
        self.assertIn("PASSWORD NOT RESET", out.getvalue())
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("Old-owner-pass-1"))


class LoadPreviewTests(LedgerTestCase):
    def test_refuses_outside_preview_mode(self):
        with self.assertRaises(CommandError):
            call_command("load_preview", verbosity=0)

    @override_settings(PREVIEW_MODE=True)
    def test_never_loads_over_existing_data(self):
        before = Product.objects.count()  # the test catalogue already has a product
        call_command("load_preview", verbosity=0)
        self.assertEqual(Product.objects.count(), before)

    @override_settings(PREVIEW_MODE=True)
    def test_loads_the_demo_catalogue_into_an_empty_database(self):
        User.objects.all().delete()
        Product.objects.all().delete()
        call_command("load_preview", verbosity=0)
        self.assertGreater(Product.objects.filter(sku__startswith="DEMO-").count(), 50)
        self.assertFalse(User.objects.exists())
        self.assertFalse(Order.objects.exists())


class CustomDomainTests(LedgerTestCase):
    def test_settings_add_the_domains_and_keep_the_render_address(self):
        import importlib

        import config.settings as conf
        with patch.dict(os.environ, {"RENDER_EXTERNAL_HOSTNAME": "fashion-store-preview-7myr.onrender.com",
                                     "CUSTOM_DOMAINS": "avenzonet.com, WWW.avenzonet.com", "SITE_URL": "",
                                     "ALLOWED_HOSTS": ""}):
            fresh = importlib.reload(conf)
            self.assertEqual(fresh.ALLOWED_HOSTS, ["localhost", "127.0.0.1", "fashion-store-preview-7myr.onrender.com",
                                                   "avenzonet.com", "www.avenzonet.com"])
            self.assertEqual(fresh.CSRF_TRUSTED_ORIGINS, ["https://fashion-store-preview-7myr.onrender.com",
                                                          "https://avenzonet.com", "https://www.avenzonet.com"])
            self.assertEqual(fresh.SITE_URL, "https://fashion-store-preview-7myr.onrender.com")  # unchanged
            self.assertTrue(fresh.SESSION_COOKIE_SECURE and fresh.CSRF_COOKIE_SECURE and fresh.SECURE_SSL_REDIRECT)
        importlib.reload(conf)

    @override_settings(
        ALLOWED_HOSTS=["fashion-store-preview-7myr.onrender.com", "avenzonet.com", "www.avenzonet.com"],
        CSRF_TRUSTED_ORIGINS=["https://fashion-store-preview-7myr.onrender.com", "https://avenzonet.com",
                              "https://www.avenzonet.com"],
        SECURE_SSL_REDIRECT=True, SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True,
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
    def test_sign_in_works_on_every_address_and_forged_forms_are_refused(self):
        import re

        from django.test import Client
        User.objects.create_user("buyer@example.com", "a-Long-pass-2026")
        https = {"HTTP_X_FORWARDED_PROTO": "https"}
        for host in ("avenzonet.com", "www.avenzonet.com", "fashion-store-preview-7myr.onrender.com"):
            client = Client(enforce_csrf_checks=True)
            page = client.get("/account/login/", HTTP_HOST=host, **https)
            self.assertEqual(page.status_code, 200, host)
            token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
            data = {"csrfmiddlewaretoken": token, "username": "buyer@example.com", "password": "a-Long-pass-2026"}
            forged = client.post("/account/login/", data, HTTP_HOST=host, HTTP_ORIGIN="https://evil.example", **https)
            self.assertEqual(forged.status_code, 403, host)
            ok = client.post("/account/login/", data, HTTP_HOST=host, HTTP_ORIGIN=f"https://{host}", **https)
            self.assertEqual(ok.status_code, 302, host)
            self.assertIn("_auth_user_id", client.session)
        plain = Client().get("/account/login/", HTTP_HOST="avenzonet.com")
        self.assertEqual((plain.status_code, plain["Location"]), (301, "https://avenzonet.com/account/login/"))
        self.assertEqual(Client().get("/", HTTP_HOST="evil.example", **https).status_code, 400)
