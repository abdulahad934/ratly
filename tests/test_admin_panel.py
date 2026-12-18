"""Admin panel: stock ledger, refunds, order edits, roles, two-step sign-in, imports, exports and speed.
Run with: python manage.py test"""
import csv
import io
import time
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db.models import Sum
from django.test import Client
from django.urls import reverse

from apps.accounts.models import User
from apps.catalog.models import Inventory, Product, ProductVariant
from apps.dashboard import twofactor
from apps.dashboard.exports import safe_cell
from apps.dashboard.models import AuditLog
from apps.orders.models import Order
from apps.orders.services import OrderError, change_status, edit_order, record_refund
from apps.stock import services as stock
from apps.stock.models import StockMovement, Warehouse

from .test_store import StoreTestCase


class LedgerTestCase(StoreTestCase):
    def setUp(self):
        super().setUp()
        stock.reconcile_variant(self.variant)  # setUp wrote the stock directly; record it in the ledger
        self.admin = User.objects.create_superuser("admin@example.com", "x")

    def ledger(self):
        return StockMovement.objects.filter(variant=self.variant).aggregate(t=Sum("change"))["t"] or 0

    def member(self, role, email=None):
        user = User.objects.create_user(email or f"{role.split()[0].lower()}@example.com", "x", is_staff=True)
        user.groups.set([Group.objects.get(name=role)])
        return user


class StockLedgerTests(LedgerTestCase):
    def test_order_and_cancel_move_stock_through_the_ledger(self):
        order = self.order()
        self.assertEqual((self.stock, self.ledger()), (4, 4))
        sale = StockMovement.objects.get(order=order, reason=StockMovement.Reason.SALE)
        self.assertEqual((sale.change, sale.balance_after), (-1, 4))
        change_status(order, "cancelled", self.admin)
        self.assertEqual((self.stock, self.ledger()), (5, 5))

    def test_sale_takes_from_the_main_warehouse_first_and_cancel_puts_it_back_there(self):
        main = stock.default_warehouse()
        shop = Warehouse.objects.create(name="Shop floor", code="SHOP", priority=20)
        stock.transfer(self.variant, 4, main, shop, self.admin)
        self.assertEqual((stock.balance(self.variant, main), stock.balance(self.variant, shop)), (1, 4))
        order = self.order()
        self.add(2)
        self.checkout(expected_goods="2000")
        self.assertEqual((stock.balance(self.variant, main), stock.balance(self.variant, shop), self.stock), (0, 2, 2))
        change_status(order, "cancelled", self.admin)
        self.assertEqual(stock.balance(self.variant, main), 1)

    def test_count_damage_and_check_command(self):
        main = stock.default_warehouse()
        stock.count(self.variant, main, 8, self.admin, "Counted")
        self.assertEqual((self.stock, self.ledger()), (8, 8))
        stock.record_damage(self.variant, 2, main, "stock", self.admin, "Torn")
        self.assertEqual(self.stock, 6)
        with self.assertRaises(stock.StockError):
            stock.transfer(self.variant, 50, main, Warehouse.objects.create(name="B", code="B"), self.admin)
        out = io.StringIO()
        call_command("check_stock", stdout=out)
        self.assertIn("corrected 0 ", out.getvalue().lower())  # the ledger and the stock totals agree

    def test_returned_items_go_back_and_damaged_ones_do_not(self):
        self.add(3)
        self.checkout(expected_goods="3000")
        order = Order.objects.latest("id")
        for status in ("confirmed", "shipped", "delivered", "returned"):
            change_status(Order.objects.get(pk=order.pk), status, self.admin)
        item = order.items.get()
        before = self.stock
        stock.receive_return(order, {item.pk: (2, 1)}, stock.default_warehouse(), self.admin)
        self.assertEqual(self.stock, before + 2)
        with self.assertRaises(stock.StockError):  # only 3 were sold
            stock.receive_return(order, {item.pk: (1, 0)}, stock.default_warehouse(), self.admin)

    def test_stock_page_edit_is_a_difference(self):
        self.client.force_login(self.admin)
        inventory = Inventory.objects.get(variant=self.variant)
        self.order()  # sells one while the page was open: 4 left
        self.client.post(reverse("dashboard:inventory"), {f"old-{inventory.pk}": "5", f"stock-{inventory.pk}": "7",
                                                          f"low-{inventory.pk}": "2"})
        self.assertEqual((self.stock, self.ledger()), (6, 6))  # +2 on top of the sale, not overwritten to 7


class RefundAndEditTests(LedgerTestCase):
    def refund_due(self):
        order = self.order()
        Order.objects.filter(pk=order.pk).update(status="cancelled", payment_status="refund_due")
        return Order.objects.get(pk=order.pk)

    def test_part_then_full_refund(self):
        order = self.refund_due()
        with self.assertRaises(OrderError):
            record_refund(order, order.total + 1, "bkash", self.admin)
        record_refund(order, Decimal(100), "bkash", self.admin, "TRX1")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "refund_due")
        record_refund(order, order.total - 100, "bkash", self.admin, "TRX2")
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.status, order.refunded_amount), ("refunded", "refunded", order.total))

    def test_refund_page_is_audited_and_needs_permission(self):
        order = self.refund_due()
        self.client.force_login(self.member("Customer Support"))
        self.assertEqual(self.client.post(reverse("dashboard:order_refund", args=[order.pk]),
                                          {"amount": "50", "method": "cash"}).status_code, 403)
        self.client.force_login(self.member("Accounts Manager"))
        self.client.post(reverse("dashboard:order_refund", args=[order.pk]), {"amount": "50", "method": "cash"})
        self.assertEqual(order.refunds.count(), 1)
        self.assertTrue(AuditLog.objects.filter(action="refund").exists())

    def test_edit_order_recalculates_and_locks_after_shipping(self):
        order = self.order()
        changes = edit_order(order, {"phone": "01811111111", "delivery_charge": Decimal(150)}, self.admin)
        order.refresh_from_db()
        self.assertEqual(set(changes), {"phone", "delivery_charge"})
        self.assertEqual(order.total, order.subtotal - order.discount + 150)
        change_status(order, "confirmed", self.admin)
        change_status(Order.objects.get(pk=order.pk), "shipped", self.admin)
        with self.assertRaises(OrderError):
            edit_order(Order.objects.get(pk=order.pk), {"phone": "01822222222"}, self.admin)


class RoleTests(LedgerTestCase):
    def test_roles_exist_and_limit_access(self):
        self.assertEqual(Group.objects.filter(name__in=["Super Admin", "Store Manager", "Order Manager", "Inventory Manager",
                                                        "Accounts Manager", "Marketing Manager", "Customer Support"]
                                              ).count(), 7)
        cases = {"Order Manager": ("dashboard:orders", "dashboard:settings"),
                 "Inventory Manager": ("dashboard:inventory", "dashboard:customers"),
                 "Customer Support": ("dashboard:customers", "dashboard:transactions"),
                 "Marketing Manager": ("dashboard:promotions", "dashboard:refunds"),
                 "Accounts Manager": ("dashboard:refunds", "dashboard:staff")}
        for role, (allowed, refused) in cases.items():
            client = Client()
            client.force_login(self.member(role))
            self.assertEqual(client.get(reverse(allowed)).status_code, 200, role)
            self.assertEqual(client.get(reverse(refused)).status_code, 403, role)

    def test_only_super_admins_manage_staff_backups_and_sign_ins(self):
        self.client.force_login(self.member("Store Manager"))
        for name in ("dashboard:staff", "dashboard:roles", "dashboard:backups", "dashboard:logins"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_cost_prices_stay_hidden_without_finance_access(self):
        Product.objects.filter(pk=self.product.pk).update(cost_price=420)
        self.client.force_login(self.member("Inventory Manager"))
        page = self.client.get(reverse("dashboard:product", args=[self.product.pk]))
        self.assertNotContains(page, 'name="cost_price"')
        self.assertNotContains(page, "420")
        export = self.client.get(reverse("dashboard:products") + "?export=csv").content.decode("utf-8-sig")
        row = next(r for r in csv.reader(io.StringIO(export)) if r and r[0] == "T-1")
        self.assertEqual(row[5], "")
        self.client.post(reverse("dashboard:product", args=[self.product.pk]), {
            "name": "Silk Dress", "sku": "T-1", "category": self.women.pk, "price": "1000", "status": "active",
            "new_stock": 0, "sizes": [self.size.pk], "colors": [self.color.pk], "cost_price": "1"})
        self.product.refresh_from_db()
        self.assertEqual(self.product.cost_price, 420)  # a hidden field cannot be changed either

    def test_customer_export_needs_its_own_permission(self):
        self.client.force_login(self.member("Order Manager"))  # can export data, but not customers' details
        self.assertEqual(self.client.get(reverse("dashboard:orders") + "?export=csv").status_code, 403)

    def test_last_super_admin_cannot_remove_themselves(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:staff_edit", args=[self.admin.pk]),
                         {"email": self.admin.email, "role": "Store Manager", "is_active": "on"})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_superuser)


class TwoFactorTests(LedgerTestCase):
    def test_rfc_6238_vectors(self):
        import base64
        secret = base64.b32encode(b"12345678901234567890").decode()
        for when, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924")):
            self.assertEqual(twofactor.code_at(secret, when // 30), code)

    def test_staff_sign_in_asks_for_the_code_and_codes_work_once(self):
        staff = self.member("Order Manager")
        secret = twofactor.start_setup(staff)
        now = int(time.time()) // 30
        backup = twofactor.confirm_setup(staff, twofactor.code_at(secret, now))
        self.assertEqual(len(backup), 8)
        client = Client()
        response = client.post(reverse("accounts:login"), {"username": staff.email, "password": "x"})
        self.assertRedirects(response, reverse("accounts:login_verify"), fetch_redirect_response=False)
        self.assertEqual(client.get(reverse("dashboard:orders")).status_code, 302)  # not signed in yet
        client.post(reverse("accounts:login_verify"), {"code": "000000"})
        self.assertEqual(client.get(reverse("dashboard:orders")).status_code, 302)
        client.post(reverse("accounts:login_verify"), {"code": backup[0]})
        self.assertEqual(client.get(reverse("dashboard:orders")).status_code, 200)
        self.assertFalse(twofactor.verify(staff, backup[0]))  # a backup code works once
        self.assertFalse(twofactor.verify(staff, twofactor.code_at(secret, now)))  # so does an app code


class ImportExportTests(LedgerTestCase):
    def upload(self, text, check_only=False):
        data = {"file": SimpleUploadedFile("p.csv", text.encode("utf-8"), "text/csv")}
        if check_only:
            data["check_only"] = "1"
        return self.client.post(reverse("dashboard:products_import"), data)

    def test_import_checks_then_saves_and_rejects_bad_files_whole(self):
        self.client.force_login(self.admin)
        good = "sku,name,category,price,cost_price\nNEW-1,Linen Shirt,women,1500,700\nT-1,,,1200,\n"
        self.upload(good, check_only=True)
        self.assertFalse(Product.objects.filter(sku="NEW-1").exists())
        self.upload(good)
        new = Product.objects.get(sku="NEW-1")
        self.assertEqual((new.price, new.cost_price, new.variants.count()), (1500, 700, 1))
        self.product.refresh_from_db()
        self.assertEqual((self.product.price, self.product.name), (1200, "Silk Dress"))
        self.upload("sku,name,category,price\nNEW-2,Good,women,100\nNEW-3,Bad,nowhere,abc\n")
        self.assertFalse(Product.objects.filter(sku="NEW-2").exists())

    def test_spreadsheet_formulas_are_neutralised(self):
        for text in ("=HYPERLINK(\"x\")", "+1", "-2+3", "@SUM(A1)"):
            self.assertTrue(safe_cell(text).startswith("'"), text)
        self.assertEqual(safe_cell(Decimal("-5")), Decimal("-5"))

    def test_exports_and_reports_download(self):
        self.order()
        self.client.force_login(self.admin)
        for url in ("dashboard:orders", "dashboard:products", "dashboard:customers", "dashboard:inventory"):
            for fmt in ("csv", "xlsx"):
                response = self.client.get(reverse(url) + f"?export={fmt}")
                self.assertEqual(response.status_code, 200, (url, fmt))
                self.assertIn("attachment", response["Content-Disposition"])
        self.assertTrue(AuditLog.objects.filter(action="export").exists())

    def test_large_exports_are_prepared_in_the_background_for_the_requester_only(self):
        self.client.force_login(self.admin)
        with patch("apps.dashboard.exports.INSTANT_LIMIT", 0), self.captureOnCommitCallbacks(execute=True):
            response = self.client.get(reverse("dashboard:products") + "?export=csv")
        self.assertRedirects(response, reverse("dashboard:downloads"), fetch_redirect_response=False)
        from apps.dashboard.jobs import claim, run
        from apps.dashboard.models import Job
        with self.settings(PRIVATE_DIR=__import__("pathlib").Path(__import__("tempfile").mkdtemp())):
            job = claim()
            run(job)
            job.refresh_from_db()
            self.assertEqual(job.status, Job.Status.DONE)
            self.assertEqual(self.client.get(reverse("dashboard:download", args=[job.pk])).status_code, 200)
            other = Client()
            other.force_login(User.objects.create_superuser("other@example.com", "x"))
            self.assertEqual(other.get(reverse("dashboard:download", args=[job.pk])).status_code, 404)


class SpeedTests(LedgerTestCase):
    """Query counts must not grow with the number of rows (no N+1 queries)."""

    def setUp(self):
        super().setUp()
        for n in range(30):
            p = Product.objects.create(name=f"Product {n}", sku=f"P-{n}", category=self.women, price=500 + n)
            ProductVariant.objects.create(product=p, size=self.size, color=self.color)
        for _ in range(5):
            self.order()
        self.client.force_login(self.admin)

    def queries(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        return len(ctx)

    def test_pages_use_a_fixed_number_of_queries(self):
        limits = {"/dashboard/": 38,  # eleven widgets, each a fixed number of queries, plus the Messages badge count "/dashboard/panel/charts/": 10, "/dashboard/orders/": 14, "/dashboard/products/": 14,
                  "/dashboard/inventory/": 14, "/dashboard/customers/": 14, "/dashboard/reports/?report=sales": 20,
                  f"/dashboard/orders/{Order.objects.first().pk}/": 22}
        for url, limit in limits.items():
            self.assertLessEqual(self.queries(url), limit, url)


class AdminSignInTests(LedgerTestCase):
    def test_signed_out_visitors_go_to_the_admin_sign_in(self):
        response = Client().get("/dashboard/orders/")
        self.assertRedirects(response, "/dashboard/login/?next=/dashboard/orders/", fetch_redirect_response=False)
        page = Client().get("/dashboard/login/")
        self.assertContains(page, "Sign in to the admin panel")
        self.assertNotContains(page, 'class="header')  # not the shop's header or footer

    def test_admin_signs_in_and_lands_on_the_dashboard(self):
        client = Client()
        response = client.post("/dashboard/login/", {"username": "ADMIN@example.com", "password": "x"})
        self.assertRedirects(response, "/dashboard/", fetch_redirect_response=False)
        self.assertContains(client.get("/dashboard/"), "Revenue")
        response = Client().post("/dashboard/login/?next=/dashboard/orders/",
                                 {"username": "admin@example.com", "password": "x", "next": "/dashboard/orders/"})
        self.assertRedirects(response, "/dashboard/orders/", fetch_redirect_response=False)
        response = Client().post("/dashboard/login/", {"username": "admin@example.com", "password": "x",
                                                       "next": "https://evil.example/"})
        self.assertRedirects(response, "/dashboard/", fetch_redirect_response=False)

    def test_staff_using_the_shop_sign_in_also_land_on_the_dashboard(self):
        response = Client().post(reverse("accounts:login"), {"username": "admin@example.com", "password": "x"})
        self.assertRedirects(response, "/dashboard/", fetch_redirect_response=False)
        User.objects.create_user("shopper@example.com", "x")
        response = Client().post(reverse("accounts:login"), {"username": "shopper@example.com", "password": "x"})
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)

    def test_customers_are_refused_and_not_signed_in(self):
        User.objects.create_user("shopper@example.com", "x")
        client = Client()
        page = client.post("/dashboard/login/", {"username": "shopper@example.com", "password": "x"})
        self.assertContains(page, "customer account")
        self.assertNotIn("_auth_user_id", client.session)
        client.force_login(User.objects.get(email="shopper@example.com"))
        denied = client.get("/dashboard/")
        self.assertEqual(denied.status_code, 403)
        self.assertContains(denied, "cannot open the admin panel", status_code=403)
        client.post("/dashboard/switch-account/")
        self.assertNotIn("_auth_user_id", client.session)

    def test_wrong_password_is_refused(self):
        page = Client().post("/dashboard/login/", {"username": "admin@example.com", "password": "wrong"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "alert--error")
