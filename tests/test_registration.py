"""Customer registration with email confirmation, no account enumeration, and admin/customer separation.
Run with: python manage.py test"""
import re

from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import CustomerProfile, GoogleAccount, User
from apps.accounts.verification import is_verified, mark_verified

FORM = {"first_name": "Mina", "last_name": "Rahman", "email": "Mina@Example.com", "phone": "01712345678",
        "password1": "Str0ng-pass-2026", "password2": "Str0ng-pass-2026"}


def link_in(message):
    return re.search(r"https?://\S+/account/verify/\S+/", message.body).group(0).split("testserver", 1)[-1]


@override_settings(EMAIL_VERIFICATION="required")
class ConfirmedRegistrationTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_new_customer_confirms_email_before_first_sign_in(self):
        response = self.client.post(reverse("accounts:register"), FORM)
        self.assertRedirects(response, reverse("accounts:verify_sent"))
        self.assertNotIn("_auth_user_id", self.client.session)
        user = User.objects.get(email="mina@example.com")
        self.assertFalse(user.is_staff or is_verified(user))
        self.assertTrue(user.check_password("Str0ng-pass-2026"))  # hashed, not stored as typed
        self.assertNotEqual(user.password, "Str0ng-pass-2026")
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r"/account/verify/[^/\s]+/[^/\s]+/", mail.outbox[0].body).group(0)
        login = self.client.post(reverse("accounts:login"), {"username": "mina@example.com",
                                                             "password": "Str0ng-pass-2026"})
        self.assertContains(login, "Please confirm your email address first")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.client.get(link), reverse("accounts:dashboard"))
        self.assertTrue(is_verified(user))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 400)  # one-time
        login = self.client.post(reverse("accounts:login"), {"username": "mina@example.com",
                                                             "password": "Str0ng-pass-2026"})
        self.assertRedirects(login, reverse("accounts:dashboard"), fetch_redirect_response=False)

    def test_registering_a_taken_email_looks_the_same_and_tells_only_the_owner(self):
        owner = User.objects.create_user("mina@example.com", "Owner-pass-2026")
        response = self.client.post(reverse("accounts:register"), FORM)
        self.assertRedirects(response, reverse("accounts:verify_sent"))  # same answer as a new email
        self.assertEqual(User.objects.filter(email__iexact="mina@example.com").count(), 1)
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("Owner-pass-2026"))  # untouched
        self.assertEqual(mail.outbox[0].to, ["mina@example.com"])
        self.assertIn("already have one", mail.outbox[0].body)

    def test_resend_never_reveals_whether_an_account_exists(self):
        a = self.client.post(reverse("accounts:verify_resend"), {"email": "nobody@example.com"}, follow=True)
        User.objects.create_user("someone@example.com", "x-Long-pass-1")
        b = self.client.post(reverse("accounts:verify_resend"), {"email": "someone@example.com"}, follow=True)
        text = "If that email needs confirming"
        self.assertContains(a, text)
        self.assertContains(b, text)
        self.assertEqual(len(mail.outbox), 1)

    def test_bad_or_tampered_links_are_refused(self):
        self.assertEqual(self.client.get("/account/verify/xx/yy-zz/").status_code, 400)
        user = User.objects.create_user("t@example.com", "x-Long-pass-1")
        CustomerProfile.objects.create(user=user)
        self.assertEqual(self.client.get(f"/account/verify/{user.pk}/bad-token/").status_code, 400)
        self.assertFalse(is_verified(user))

    def test_weak_mismatched_and_invalid_inputs_are_explained(self):
        bad = {**FORM, "email": "not-an-email", "password2": "different-Pass-1"}
        page = self.client.post(reverse("accounts:register"), bad)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Enter a valid email address")
        self.assertContains(page, "didn")  # Django: "The two password fields didn't match."
        weak = self.client.post(reverse("accounts:register"), {**FORM, "password1": "12345678", "password2": "12345678"})
        self.assertContains(weak, "too common")
        self.assertFalse(User.objects.exists())

    def test_existing_unconfirmed_accounts_still_sign_in(self):
        """Accounts from before confirmation was switched on are not locked out."""
        User.objects.create_user("old@example.com", "Old-customer-1")
        response = self.client.post(reverse("accounts:login"), {"username": "old@example.com",
                                                                "password": "Old-customer-1"})
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)


@override_settings(EMAIL_VERIFICATION="off")
class InstantRegistrationTests(TestCase):
    def test_without_email_set_up_customers_are_signed_in_straight_away(self):
        response = self.client.post(reverse("accounts:register"), FORM)
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)
        self.assertIn("_auth_user_id", self.client.session)
        self.client.logout()
        page = self.client.post(reverse("accounts:register"), FORM)  # duplicate: plain message on screen
        self.assertContains(page, "already exists")
        self.assertEqual(User.objects.filter(email="mina@example.com").count(), 1)


class AdminSeparationTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_customer_sign_in_never_opens_the_admin_panel(self):
        User.objects.create_user("c@example.com", "Cust0mer-pass!")
        self.client.post(reverse("accounts:login"), {"username": "c@example.com", "password": "Cust0mer-pass!"})
        self.assertIn(self.client.get(reverse("dashboard:overview")).status_code, (302, 403))
        refused = self.client.post(reverse("dashboard:login"), {"username": "c@example.com",
                                                                "password": "Cust0mer-pass!"})
        self.assertContains(refused, "customer account")

    def test_super_admin_password_sign_in_works_without_google(self):
        owner = User.objects.create_superuser("owner@example.com", "Owner-pass-2026")
        owner.groups.set(Group.objects.filter(name="Super Admin"))
        with self.settings(GOOGLE_OAUTH={"client_id": "", "client_secret": ""}, EMAIL_VERIFICATION="required"):
            response = self.client.post(reverse("dashboard:login"), {"username": "Owner@example.com",
                                                                     "password": "Owner-pass-2026"})
        self.assertRedirects(response, reverse("dashboard:overview"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 200)

    def test_google_joins_a_confirmed_customer_but_never_a_staff_account(self):
        from tests.test_google import CLIENT_ID  # noqa: F401 - reuse the fake Google from the Google tests
        from apps.accounts.verification import may_join
        customer = User.objects.create_user("c@example.com", "Cust0mer-pass!")
        staff = User.objects.create_user("s@example.com", "Staff-pass-2026", is_staff=True)
        self.assertFalse(may_join(customer, True))
        mark_verified(customer)
        mark_verified(staff)
        self.assertTrue(may_join(customer, True))
        self.assertFalse(may_join(customer, None))  # provider did not confirm the email
        self.assertFalse(may_join(staff, True))
        social_only = User.objects.create_user("g@example.com", None)
        GoogleAccount.objects.create(user=social_only, sub="g-1", email="g@example.com")
        self.assertTrue(may_join(social_only, True))
