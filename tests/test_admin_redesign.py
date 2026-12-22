"""Admin panel redesign: quotation and sample queues, list switches, returns queue, roles and the Messages side pane.
Run with: python manage.py test tests.test_admin_redesign"""
from django.contrib.auth.models import Group, Permission
from django.urls import reverse

from apps.accounts.models import User
from apps.catalog.models import Brand, Category
from apps.core.models import Banner
from apps.dashboard.models import AuditLog
from apps.marketplace.models import Conversation, QuotationRequest, SampleRequest
from apps.orders.models import Order
from apps.orders.services import change_status

from .test_admin_panel import LedgerTestCase
from .test_messaging import MessagingCase


class RequestCase(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.buyer = User.objects.create_user("buyer-r@example.com", "x", first_name="Rafi")
        self.rfq = QuotationRequest.objects.create(buyer=self.buyer, product=self.product, title="৫০ জোড়া boots",
                                                   details="EU 42", quantity=50, unit="pair", deliver_to="Dhaka")
        self.sample = SampleRequest.objects.create(buyer=self.buyer, product=self.product, variant=self.variant,
                                                   product_name=self.product.name, quantity=1, unit_price=100,
                                                   phone="01700000000", address="Dhaka")


class RequestTests(RequestCase):
    def test_quote_moves_the_request_to_quoted_and_reaches_the_customer(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:quotations")), "৫০ জোড়া boots")
        url = reverse("dashboard:quotation", args=[self.rfq.pk])
        bad = self.client.post(url, {"unit_price": "", "lead_time_days": "7"})
        self.assertEqual((bad.status_code, self.rfq.quotes.count()), (200, 0))
        self.client.post(url, {"unit_price": "850", "lead_time_days": "7", "note": "Ready"})
        self.assertEqual(self.rfq.quotes.get().unit_price, 850)
        self.client.post(url, {"unit_price": "800", "lead_time_days": "7"})  # changes it, never adds a second one
        self.assertEqual(self.rfq.quotes.get().unit_price, 800)
        self.assertNotContains(self.client.get(reverse("dashboard:quotations")), "৫০ জোড়া boots")
        self.assertContains(self.client.get(reverse("dashboard:quotations") + "?state=quoted"), "৫০ জোড়া boots")
        self.assertEqual(AuditLog.objects.filter(action__in=["quote_send", "quote_edit"]).count(), 2)

    def test_sample_follows_its_steps(self):
        self.client.force_login(self.admin)
        url = reverse("dashboard:sample", args=[self.sample.pk])
        self.client.post(url, {"status": "delivered"})  # a step cannot be skipped
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.status, "requested")
        self.client.post(url, {"status": "declined"})  # declining needs a reason
        self.sample.refresh_from_db()
        self.assertEqual(self.sample.status, "requested")
        for step in ("accepted", "shipped", "delivered"):
            self.client.post(url, {"status": step, "seller_note": "ঠিক আছে"})
            self.sample.refresh_from_db()
            self.assertEqual(self.sample.status, step)

    def test_only_staff_who_answer_buyers_may_open_them(self):
        pages = [reverse("dashboard:quotations"), reverse("dashboard:quotation", args=[self.rfq.pk]),
                 reverse("dashboard:samples"), reverse("dashboard:sample", args=[self.sample.pk])]
        self.client.force_login(self.member("Order Manager"))
        self.assertEqual({self.client.get(u).status_code for u in pages}, {403})
        self.client.force_login(self.buyer)
        self.assertNotIn(200, {self.client.get(u).status_code for u in pages})
        self.client.force_login(self.member("Store Manager"))
        self.assertEqual({self.client.get(u).status_code for u in pages}, {200})


class ListActionTests(LedgerTestCase):
    def test_switch_changes_one_field_and_is_logged(self):
        category = Category.objects.create(name="Switch test", slug="switch-test")
        url = reverse("dashboard:crud_switch", args=["categories", category.pk])
        self.client.force_login(self.member("Customer Support"))
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.member("Product Manager"))
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        category.refresh_from_db()
        self.assertFalse(category.is_active)
        self.assertTrue(AuditLog.objects.filter(object_id=str(category.pk), action__startswith="categories").exists())

    def test_sections_without_a_switch_have_no_switch_address(self):
        self.client.force_login(self.admin)
        brand = Brand.objects.create(name="B")
        self.assertEqual(self.client.post(reverse("dashboard:crud_switch", args=["brands", brand.pk])).status_code, 404)

    def test_banners_move_only_within_their_place(self):
        Banner.objects.all().delete()
        place, other = [value for value, _ in Banner._meta.get_field("placement").choices][:2]
        a, b = (Banner.objects.create(title=t, placement=place, order=n) for n, t in enumerate("ab"))
        c = Banner.objects.create(title="c", placement=other, order=0)
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:crud_move", args=["banners", b.pk]), {"move": "up"})
        self.assertEqual(list(Banner.objects.filter(placement=place).order_by("order")), [b, a])
        c.refresh_from_db()
        self.assertEqual(c.order, 0)


class ReturnsTests(LedgerTestCase):
    def test_returned_order_shows_its_reason_and_what_is_left_to_refund(self):
        order = self.order()
        for step in ("confirmed", "processing", "packed", "shipped", "delivered"):
            order = change_status(order, step, self.admin)
        change_status(order, "returned", self.admin, "Returned: too small")
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:refunds"))
        self.assertContains(page, order.number)
        self.assertContains(page, "Returned: too small")
        self.assertContains(self.client.get(reverse("dashboard:refunds") + "?show=due"), order.number)
        self.assertNotContains(self.client.get(reverse("dashboard:refunds") + "?show=sent"), order.number)

    def test_staff_without_order_access_see_only_refunds(self):
        order = self.order()
        Order.objects.filter(pk=order.pk).update(status="returned", payment_status="refund_due")
        person = User.objects.create_user("refunds@example.com", "x", is_staff=True)
        person.user_permissions.add(Permission.objects.get(codename="view_refund"))
        self.client.force_login(person)
        page = self.client.get(reverse("dashboard:refunds"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, order.number)


class RoleTests(LedgerTestCase):
    def test_saving_a_role_keeps_permissions_the_page_does_not_list(self):
        group = Group.objects.create(name="Helper")
        hidden = Permission.objects.filter(content_type__app_label="sessions").first()
        group.permissions.add(hidden)
        shown = Permission.objects.get(codename="answer_buyers")
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:roles") + f"?role={group.pk}")
        self.assertContains(page, "Messages and requests")
        self.client.post(reverse("dashboard:roles"), {"group": group.pk, "perms": [shown.pk]})
        self.assertEqual(set(group.permissions.all()), {hidden, shown})
        self.client.post(reverse("dashboard:roles"), {"group": group.pk})
        self.assertEqual(set(group.permissions.all()), {hidden})


class EmailSmsTests(LedgerTestCase):
    def test_page_tells_what_is_really_connected(self):
        self.client.force_login(self.member("Marketing Manager"))
        self.assertEqual(self.client.get(reverse("dashboard:email_sms")).status_code, 200)
        self.client.force_login(self.member("Customer Support"))
        self.assertEqual(self.client.get(reverse("dashboard:email_sms")).status_code, 403)


class MessageOrderTests(MessagingCase):
    def test_customer_orders_show_only_with_order_access(self):
        self.chat()
        conversation = Conversation.objects.get()
        order = Order.objects.create(user=self.buyer, full_name="Rafi", phone="01700000000", email="buyer@example.com",
                                     address="Dhaka", district="Dhaka", subtotal=100, delivery_charge=0, total=100)
        url = reverse("dashboard:messages") + f"?c={conversation.pk}"
        self.assertContains(self.staff_client().get(url), order.number)
        helper = User.objects.create_user("helper@example.com", "x", is_staff=True)
        helper.user_permissions.set(Permission.objects.filter(
            codename__in=["view_conversation", "change_conversation", "answer_buyers"]))
        page = self.staff_client(helper).get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Their orders")
