"""Website traffic: unique visitors, page views and keeping local and preview visits apart.
Run with: python manage.py test tests.test_traffic"""
from datetime import timedelta
from unittest.mock import patch

from django.db import DatabaseError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.dashboard import reports
from apps.marketing import traffic
from apps.marketing.models import DailyVisit, VisitReturn

from .test_admin_panel import LedgerTestCase

UA = {"HTTP_USER_AGENT": "Mozilla/5.0 (Windows NT 10.0) Chrome/140 Safari/537.36"}
SHOP = "www.avenzo-shop.com"
public = override_settings(SITE_URL=f"https://{SHOP}", ALLOWED_HOSTS=["*"], CUSTOM_DOMAINS=[], PREVIEW_MODE=False, DEBUG=False)


@public
class TrafficTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()

    def visit(self, browser, ago=0, host=SHOP, path="/", **extra):
        with patch("apps.marketing.traffic.timezone.localdate", return_value=self.today - timedelta(days=ago)):
            return browser.get(path, HTTP_HOST=host, **{**UA, **extra})

    def now(self, source="public"):
        return {r["key"]: (r["visitors"], r["views"]) for r in traffic.periods(source)["rows"]}

    def test_returning_visitor_counts_once_in_every_period(self):
        a, b = self.client_class(), self.client_class()
        for ago in (20, 5, 1, 0, 0):
            self.visit(a, ago)
        self.visit(b, 20)
        self.assertEqual(self.now(), {"today": (1, 2), "7": (1, 4), "30": (2, 6)})
        self.assertEqual(sum(DailyVisit.objects.values_list("visitors", flat=True)), 5)  # what adding up days would say

    def test_a_visit_before_the_period_does_not_hide_the_visitor(self):
        a = self.client_class()
        self.visit(a, 10)
        self.visit(a, 2)
        self.assertEqual((self.now()["7"], self.now()["30"]), ((1, 1), (1, 2)))

    def test_background_requests_robots_and_files_are_not_page_views(self):
        a = self.client_class()
        self.visit(a, HTTP_HX_REQUEST="true")
        self.visit(a, HTTP_X_REQUESTED_WITH="fetch")
        self.visit(a, HTTP_SEC_FETCH_DEST="empty")
        self.visit(a, HTTP_SEC_PURPOSE="prefetch")
        self.visit(a, HTTP_USER_AGENT="Googlebot/2.1")
        self.visit(a, path="/no-such-page/")
        self.visit(a, path="/dashboard/login/")
        self.assertFalse(DailyVisit.objects.exists())

    def test_local_and_preview_visits_never_reach_the_public_figures(self):
        for host in ("localhost:8000", "127.0.0.1:8000", "192.168.0.7:8000", "[::1]:8000"):
            self.visit(self.client_class(), host=host)
        self.visit(self.client_class(), host="shop-preview.onrender.com")
        with override_settings(PREVIEW_MODE=True):
            self.visit(self.client_class())
        with override_settings(DEBUG=True):
            self.visit(self.client_class())
        self.assertEqual(self.now()["30"], (0, 0))
        self.assertEqual((self.now("local")["today"], self.now("preview")["today"]), ((5, 5), (2, 2)))
        self.assertEqual(reports.visitors(self.today, self.today), 0)
        self.visit(self.client_class(), host="avenzo-shop.com")
        self.assertEqual(self.now()["today"], (1, 1))

    def test_days_without_page_views_stay_visible_but_out_of_the_totals(self):
        old = self.today - timedelta(days=3)
        DailyVisit.objects.create(day=old, visitors=9)
        self.assertIsNone(traffic.counting_since())
        self.visit(self.client_class())
        self.assertEqual(self.now()["7"], (1, 1))
        row = next(r for r in traffic.daily(old, self.today) if r["day"] == old)
        self.assertEqual((row["visitors"], row["views"]), (9, None))

    def test_only_a_date_is_kept_in_the_browser_and_bad_values_are_ignored(self):
        a = self.client_class()
        self.visit(a)
        cookie = a.cookies["vd"]
        self.assertEqual((cookie.value, cookie["httponly"]), (self.today.isoformat(), True))
        for value in ("nonsense", "2999-01-01"):
            b = self.client_class()
            b.cookies["vd"] = value
            self.assertEqual(self.visit(b).status_code, 200)
        self.assertEqual(self.now()["today"], (3, 3))
        self.assertFalse(VisitReturn.objects.exists())

    def test_a_counting_problem_never_breaks_the_page(self):
        with patch("apps.marketing.traffic.add", side_effect=DatabaseError("locked")), self.assertLogs("apps.marketing.traffic"):
            self.assertEqual(self.visit(self.client).status_code, 200)


class TrafficPagesTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        DailyVisit.objects.create(day=today, source="public", visitors=41, page_views=1234)
        DailyVisit.objects.create(day=today, source="local", visitors=7, page_views=777)

    def test_card_shows_the_public_store_only(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:overview"))
        for text in ("Website Traffic", "Unique Visitors", "Page Views", "Last 7 Days", "Last 30 Days", "1,234"):
            self.assertContains(page, text)
        self.assertNotContains(page, ">777<")

    def test_report_switches_between_websites_and_exports(self):
        self.client.force_login(self.admin)
        url = reverse("dashboard:reports") + "?report=traffic"
        self.assertContains(self.client.get(url), "1,234")
        self.assertContains(self.client.get(url + "&source=local"), "777")
        self.assertContains(self.client.get(url + "&source=bad"), "1,234")
        self.assertIn("1234", self.client.get(url + "&export=csv").content.decode("utf-8-sig"))

    def test_needs_the_reports_permission(self):
        self.client.force_login(self.member("Customer Support"))
        self.assertNotContains(self.client.get(reverse("dashboard:overview")), "Website Traffic")
        self.assertEqual(self.client.get(reverse("dashboard:reports") + "?report=traffic").status_code, 403)
