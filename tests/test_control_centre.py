"""Admin control centre: homepage sections, dashboard widgets, payment-method pages, SEO, health, roles and reports.
Run with: python manage.py test"""
from django.contrib.auth.models import Group
from django.test import Client
from django.urls import reverse

from apps.core import home_sections
from apps.core.models import SiteSettings
from apps.dashboard.models import AuditLog, DashboardLayout

from .test_admin_panel import LedgerTestCase


class HomepageControlTests(LedgerTestCase):
    def test_sections_can_be_reordered_and_switched_off_and_the_shop_follows(self):
        self.client.force_login(self.admin)
        keys = list(home_sections.KEYS)
        order = ["newsletter"] + [k for k in keys if k != "newsletter"]
        on = [k for k in order if k != "gallery"]
        response = self.client.post(reverse("dashboard:homepage"), {"order": order, "on": on})
        self.assertRedirects(response, reverse("dashboard:homepage"))
        saved = home_sections.enabled(SiteSettings.objects.get(pk=1).home_sections)
        self.assertEqual(saved[0], "newsletter")
        self.assertNotIn("gallery", saved)
        self.assertTrue(AuditLog.objects.filter(action="homepage_change").exists())
        shop = self.client.get("/")
        self.assertEqual(shop.status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard:homepage")), "Homepage sections")

    def test_unknown_keys_are_ignored_and_missing_sections_are_added(self):
        cleaned = home_sections.clean([{"key": "evil", "on": True}, {"key": "hero", "on": True},
                                       {"key": "shop_catalogue", "on": True}, {"key": "market_power", "on": False}])
        self.assertEqual(cleaned[0], {"key": "hero", "on": True})
        self.assertEqual(cleaned[1], {"key": "shop_catalogue", "on": True})
        self.assertEqual(cleaned[2], {"key": "market_power", "on": False})
        self.assertEqual({c["key"] for c in cleaned}, set(home_sections.KEYS))
        # Sections the saved layout did not know about are added switched off.
        self.assertIn({"key": "gallery", "on": False}, cleaned)

    def test_a_layout_saved_before_the_marketplace_shows_the_marketplace_homepage(self):
        old = [{"key": "hero", "on": True}, {"key": "gallery", "on": True}]
        self.assertEqual(home_sections.clean(old), home_sections.default())
        self.assertEqual(home_sections.enabled(old)[0], "shop_hero")

    def test_staff_without_banner_rights_cannot_change_the_homepage(self):
        self.client.force_login(self.member("Order Manager"))
        self.assertEqual(self.client.get(reverse("dashboard:homepage")).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:homepage"), {"order": ["hero"]}).status_code, 403)


class WidgetLayoutTests(LedgerTestCase):
    def test_layout_is_saved_per_person_and_can_be_reset(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:overview_layout"), {"order": ["activity", "kpis"], "show": ["activity", "kpis"]})
        layout = DashboardLayout.objects.get(user=self.admin)
        self.assertEqual(layout.order[:2], ["activity", "kpis"])
        self.assertIn("charts", layout.hidden)
        page = self.client.get(reverse("dashboard:overview"))
        self.assertContains(page, "Live order activity")
        self.assertNotContains(page, 'class="viz')
        self.client.post(reverse("dashboard:overview_layout"), {"reset": "1"})
        self.assertFalse(DashboardLayout.objects.filter(user=self.admin).exists())

    def test_activity_feed_shows_real_order_events(self):
        order = self.order()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:activity")), order.number)


class ControlPageTests(LedgerTestCase):
    def test_payment_method_pages(self):
        self.order()
        self.client.force_login(self.admin)
        for code in ("bkash", "nagad", "cod"):
            self.assertEqual(self.client.get(reverse("dashboard:payment_method", args=[code])).status_code, 200, code)
        self.assertEqual(self.client.get(reverse("dashboard:payment_method", args=["paypal"])).status_code, 404)

    def test_seo_notifications_and_reports_open(self):
        self.client.force_login(self.admin)
        for url in (reverse("dashboard:seo"), reverse("dashboard:notifications_page"),
                    reverse("dashboard:reports") + "?report=categories",
                    reverse("dashboard:reports") + "?report=sales&group=month",
                    reverse("dashboard:reports") + "?report=sales&group=week"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_sales_by_category_counts_real_order_lines(self):
        self.order()
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:reports") + "?report=categories")
        self.assertContains(page, self.product.category.name)

    def test_health_is_for_super_admins_only(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:health")), "Database")
        self.client.force_login(self.member("Store Manager"))
        self.assertEqual(self.client.get(reverse("dashboard:health")).status_code, 403)
        customer = Client()
        customer.force_login(self.member("Customer Support", "support@example.com"))
        self.assertEqual(customer.get(reverse("dashboard:health")).status_code, 403)


class CustomRoleTests(LedgerTestCase):
    def test_super_admin_creates_a_role_from_a_copy_and_deletes_it_while_empty(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:roles"), {"action": "create", "name": "Weekend Helper",
                                                     "copy": Group.objects.get(name="Order Manager").pk})
        role = Group.objects.get(name="Weekend Helper")
        self.assertEqual(set(role.permissions.all()), set(Group.objects.get(name="Order Manager").permissions.all()))
        self.client.post(reverse("dashboard:roles"), {"action": "delete", "group": role.pk})
        self.assertFalse(Group.objects.filter(name="Weekend Helper").exists())

    def test_built_in_roles_cannot_be_deleted(self):
        self.client.force_login(self.admin)
        manager = Group.objects.get(name="Order Manager")
        self.client.post(reverse("dashboard:roles"), {"action": "delete", "group": manager.pk})
        self.assertTrue(Group.objects.filter(pk=manager.pk).exists())
        tampered = self.client.post(reverse("dashboard:roles"), {"action": "delete", "group": "abc"})
        self.assertEqual(tampered.status_code, 404)
