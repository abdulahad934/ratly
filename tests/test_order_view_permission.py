"""The customer order page (/order/<link>/): an account's order is shown to its customer and to staff who may view
orders in the dashboard (orders.view_order), and to nobody else, staff included. Guest orders and order tracking keep
their own rules. Run with: python manage.py test tests.test_order_view_permission"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse

from apps.orders.models import Order

from .test_footwear import ShoeCase


class OrderViewPermissionTests(ShoeCase):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.User = User
        self.customer = User.objects.create_user(email="owner.customer@example.com", password="pw-12345-long")
        self.other = User.objects.create_user(email="other.customer@example.com", password="pw-12345-long")
        self.mine = self.order_for(self.customer, status="pending")
        self.url = reverse("orders:detail", args=[self.mine.token])

    def order_for(self, user, **extra):
        return ShoeCase.order(self, self.variant(self.sandal, 42, "Brown"), user=user, **extra)

    def staff(self, email, *perms):
        user = self.User.objects.create_user(email=email, password="pw-12345-long", is_staff=True)
        for perm in perms:
            app, code = perm.split(".")
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=code))
        return user

    def get(self, user=None, url=None):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return self.client.get(url or self.url)

    def test_the_customer_who_owns_the_order_sees_it(self):
        page = self.get(self.customer)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, self.mine.number)

    def test_staff_without_order_view_permission_are_denied(self):
        marketing = self.staff("marketing.staff@example.com", "core.view_banner", "marketing.view_promotion",
                               "catalog.view_product")
        page = self.get(marketing)
        self.assertEqual(page.status_code, 404)
        self.assertNotContains(page, "1 Road", status_code=404)  # the address is never shown
        self.assertEqual(self.get(marketing, reverse("dashboard:order", args=[self.mine.pk])).status_code, 403)

    def test_staff_with_order_view_permission_see_it_like_in_the_dashboard(self):
        clerk = self.staff("orders.staff@example.com", "orders.view_order")
        self.assertEqual(self.get(clerk).status_code, 200)
        self.assertEqual(self.get(clerk, reverse("dashboard:order", args=[self.mine.pk])).status_code, 200)
        boss = self.User.objects.create_superuser("owner.admin@example.com", "pw-12345-long")
        self.assertEqual(self.get(boss).status_code, 200)

    def test_the_permission_alone_is_not_enough_without_a_staff_account(self):
        customer = self.User.objects.create_user(email="perm.customer@example.com", password="pw-12345-long")
        customer.user_permissions.add(Permission.objects.get(content_type__app_label="orders", codename="view_order"))
        self.assertEqual(self.get(customer).status_code, 404)

    def test_switched_off_staff_accounts_are_denied(self):
        clerk = self.staff("old.clerk@example.com", "orders.view_order")
        self.client.force_login(clerk)
        self.User.objects.filter(pk=clerk.pk).update(is_active=False)
        self.assertNotEqual(self.client.get(self.url).status_code, 200)

    def test_other_customers_and_guests_keep_the_ownership_rules(self):
        self.assertEqual(self.get(self.other).status_code, 404)
        guest = self.get()
        self.assertEqual(guest.status_code, 302)
        self.assertIn("/account/login/", guest["Location"])

    def test_only_the_owner_can_cancel_staff_included(self):
        clerk = self.staff("cancel.clerk@example.com", "orders.view_order")
        for user in (self.other, clerk):
            self.client.force_login(user)
            self.assertEqual(self.client.post(reverse("orders:cancel", args=[self.mine.token])).status_code, 404)
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.status, "pending")

    def test_guest_orders_still_open_by_their_private_link(self):
        guest_order = self.order_for(None, status="pending")
        self.assertEqual(self.get(None, reverse("orders:detail", args=[guest_order.token])).status_code, 200)

    def test_tracking_still_needs_the_matching_mobile_number_and_never_shows_the_address(self):
        from apps.accounts.phone import normalise_phone
        Order.objects.filter(pk=self.mine.pk).update(phone=normalise_phone("01712345678"))  # as checkout saves it
        wrong = self.client.post(reverse("orders:track"), {"number": self.mine.number, "phone": "01800000000"})
        self.assertContains(wrong, "could not find")
        right = self.client.post(reverse("orders:track"), {"number": self.mine.number, "phone": "01712345678"})
        self.assertNotContains(right, "could not find")
        self.assertNotContains(right, "1 Road")
