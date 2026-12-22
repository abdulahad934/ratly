"""Dashboard in the reference design: grouped menu, real figures, empty states, quick actions and permissions.
Run with: python manage.py test"""
from django.core.cache import cache
from django.urls import reverse

from apps.dashboard import nav
from apps.dashboard.models import DashboardLayout
from apps.orders.models import Order

from .test_admin_panel import LedgerTestCase

MENU = ["Dashboard", "Orders", "Products", "Inventory", "Customers", "Messages", "Shipping", "Returns", "Marketing",
        "Content Management", "Reports", "Settings"]


class MenuTests(LedgerTestCase):
    def test_super_admin_sees_the_menu_in_order(self):
        self.client.force_login(self.admin)
        labels = [i["label"] for i in nav.sidebar(self.admin, "overview")]
        self.assertEqual(labels, MENU)
        page = self.client.get(reverse("dashboard:overview")).content.decode()
        positions = [page.index(f"<span>{m}</span>") for m in MENU]
        self.assertEqual(positions, sorted(positions))

    def test_unbuilt_features_are_marked_coming_soon_and_are_not_links(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:overview"))
        for label in ("Loyalty", "Blog", "Menus"):
            self.assertContains(page, f'<span class="soon" aria-disabled="true" title="Coming soon">{label}<em>Soon</em>')
        self.assertContains(page, "Coming soon</em>")  # the Create Order quick action

    def test_related_pages_light_up_their_menu_item(self):
        menu = {i["key"]: i for i in nav.sidebar(self.admin, "movements")}
        self.assertTrue(menu["stock"]["active"])
        self.assertEqual([c["key"] for c in menu["stock"]["children"] if c["active"]], ["movements"])
        menu = {i["key"]: i for i in nav.sidebar(self.admin, "bkash")}
        self.assertTrue(menu["setup"]["active"])
        self.assertEqual([c["key"] for c in menu["setup"]["children"] if c["active"]], ["payments"])

    def test_staff_only_see_what_their_role_allows(self):
        manager = self.member("Order Manager")
        labels = [i["label"] for i in nav.sidebar(manager, "overview")]
        self.assertIn("Orders", labels)
        self.assertNotIn("Messages", labels)
        self.assertNotIn("Reports", labels)
        settings = next(i for i in nav.sidebar(manager, "overview") if i["label"] == "Settings")
        self.assertEqual([c["label"] for c in settings["children"]], ["Payment methods"])  # the only one this role may open
        self.client.force_login(manager)
        page = self.client.get(reverse("dashboard:overview"))
        self.assertNotContains(page, "Manage Staff")
        self.assertNotContains(page, reverse("dashboard:staff"))

    def test_orders_badge_counts_new_orders(self):
        cache.clear()
        self.order()
        self.assertEqual(nav.pending_orders(), Order.objects.filter(status="pending").count())

    def test_pages_outside_the_menu_are_found_by_search(self):
        self.client.force_login(self.admin)
        found = self.client.get(reverse("dashboard:search"), {"q": "stock history"})
        self.assertContains(found, reverse("dashboard:movements"))
        manager = self.member("Order Manager")
        self.client.force_login(manager)
        self.assertNotContains(self.client.get(reverse("dashboard:search"), {"q": "backups"}), reverse("dashboard:backups"))


class DashboardFigureTests(LedgerTestCase):
    def test_empty_shop_shows_zeros_and_empty_states_not_made_up_numbers(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:overview"))
        self.assertContains(page, "Total Orders")
        self.assertContains(page, "No orders in this period yet.")
        self.assertContains(page, "No sales in this period yet.")
        self.assertContains(page, "No visits to the public store counted yet.")

    def test_real_orders_reach_every_widget(self):
        order = self.order()
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:overview"))
        self.assertContains(page, order.number)
        self.assertContains(page, "<td>COD</td>")
        self.assertContains(page, f"SKU: {self.product.sku}")
        self.assertContains(page, "1 sold")
        self.assertContains(page, 'data-view-panel="orders"')
        self.assertContains(page, "donut__seg--pending")
        DashboardLayout.objects.create(user=self.admin, hidden=[])  # every optional widget switched on
        page = self.client.get(reverse("dashboard:overview"))
        self.assertContains(page, "<b>100%</b>")  # one payment method has all the revenue
        self.assertContains(page, "No earlier data to compare")

    def test_returned_orders_are_counted(self):
        order = self.order()
        Order.objects.filter(pk=order.pk).update(status=Order.Status.RETURNED)
        cache.clear()
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(page.context["cards"]["returns"], 1)
        self.assertEqual(page.context["status_groups"]["rows"][4]["count"], 1)

    def test_date_presets_and_custom_ranges(self):
        self.client.force_login(self.admin)
        for params in ({"range": "today"}, {"range": "7"}, {"range": "365"}, {"start": "2026-01-01", "end": "2026-03-01"},
                       {"start": "bad", "end": "dates"}):
            response = self.client.get(reverse("dashboard:overview"), params)
            self.assertEqual(response.status_code, 200, params)
        self.assertContains(self.client.get(reverse("dashboard:overview"), {"range": "7"}), "Last 7 Days")

    def test_quick_actions_open_working_pages(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:overview"))
        for tile in page.context["actions"]:
            if tile["url"]:
                self.assertEqual(self.client.get(tile["url"]).status_code, 200, tile["label"])

    def test_customers_are_kept_out(self):
        from apps.accounts.models import User
        customer = User.objects.create_user("shopper@example.com", "x")
        self.client.force_login(customer)
        self.assertNotEqual(self.client.get(reverse("dashboard:overview")).status_code, 200)
