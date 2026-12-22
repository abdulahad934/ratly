"""Facebook sign-in end to end against a fake provider (no network): state check, code exchange, account creation,
no take-over of existing accounts (linking only from a signed-in session), staff refused, connect/disconnect.
Adapted from the social-login branch (Facebook only). Also the customer Google button refusing staff accounts.
Run with: python manage.py test tests.test_social"""
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import GoogleAccount, SocialAccount, User
from apps.dashboard.models import LoginEvent

KEYS = {"FACEBOOK_OAUTH": {"client_id": "fb-app", "client_secret": "fb-secret", "version": "v21.0"}}


def reply(status=200, data=None):
    response = MagicMock(status_code=status, content=b"x")
    response.json.return_value = data or {}
    response.raise_for_status.side_effect = None if status < 400 else Exception("HTTP error")
    return response


@override_settings(**KEYS)
class FacebookFlowTests(TestCase):
    def setUp(self):
        cache.clear()  # the sign-in limits count across tests

    def run_flow(self, profile, mode="customer", client=None, token_status=200, next_url=""):
        client = client or self.client
        start = client.post(reverse("accounts:social_start", args=["facebook"]), {"mode": mode, "next": next_url})
        self.assertEqual(start.status_code, 302)
        location = urlparse(start["Location"])
        self.assertEqual((location.scheme, location.netloc, location.path),
                         ("https", "www.facebook.com", "/v21.0/dialog/oauth"))  # the genuine Facebook page
        query = parse_qs(location.query)
        self.assertEqual(query["redirect_uri"][0], "http://testserver/account/social/facebook/callback/")
        self.assertEqual(query["scope"][0], "email,public_profile")
        token = reply(token_status, {"access_token": "tok"} if token_status == 200 else {"error": "bad"})
        with patch("apps.accounts.social.requests.post", return_value=token) as post, \
                patch("apps.accounts.social.requests.get", return_value=reply(200, profile)) as get:
            response = client.get(reverse("accounts:social_callback", args=["facebook"]),
                                  {"code": "c0de", "state": query["state"][0]})
        return response, post, get

    def fb(self, uid="111", email="new@example.com"):
        return {"id": uid, "email": email, "first_name": "Rafi", "last_name": "Khan"}

    def test_enabled_button_posts_to_the_facebook_flow_on_sign_in_and_register(self):
        start = reverse("accounts:social_start", args=["facebook"])
        login = self.client.get(reverse("accounts:login"))
        self.assertContains(login, f'action="{start}"')
        self.assertContains(login, "Continue with Facebook")
        self.assertContains(self.client.get(reverse("accounts:register")), f'action="{start}"')
        with self.settings(FACEBOOK_OAUTH={"client_id": "", "client_secret": ""}):
            login = self.client.get(reverse("accounts:login"))
            self.assertNotContains(login, f'action="{start}"')
            self.assertContains(login, "Facebook sign-in is not available yet")
            response = self.client.post(start)
            self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)

    def test_new_facebook_user_gets_a_customer_account_and_is_signed_in(self):
        response, post, get = self.run_flow(self.fb())
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)
        user = User.objects.get(email="new@example.com")
        self.assertFalse(user.is_staff or user.is_superuser or user.has_usable_password())
        self.assertEqual((user.first_name, user.social_accounts.get().provider), ("Rafi", "facebook"))
        self.assertTrue(user.profile)  # the customer profile is saved too
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(post.call_args.kwargs["data"]["client_secret"], "fb-secret")  # server-to-server only
        self.assertIn("appsecret_proof", get.call_args.kwargs["params"])
        self.assertTrue(LoginEvent.objects.filter(user=user, success=True, detail="Facebook").exists())

    def test_second_sign_in_uses_the_same_account(self):
        self.run_flow(self.fb())
        self.client.logout()
        self.run_flow(self.fb(email="changed@example.com"))
        self.assertEqual(User.objects.filter(social_accounts__uid="111").count(), 1)
        self.assertEqual(SocialAccount.objects.get(uid="111").email, "changed@example.com")

    def test_matching_email_never_links_an_existing_account(self):
        owner = User.objects.create_user("owner@example.com", "Str0ng-pass!")
        response, _, _ = self.run_flow(self.fb(email="OWNER@example.com"))
        self.assertIn(reverse("accounts:login"), response["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertEqual(User.objects.filter(email__iexact="owner@example.com").count(), 1)  # no duplicate
        self.assertTrue(LoginEvent.objects.filter(user=owner, success=False, detail="Facebook: account exists").exists())

    def test_a_google_created_account_is_not_duplicated_or_taken_over(self):
        user = User.objects.create_user("g@example.com", None)
        GoogleAccount.objects.create(user=user, sub="g-1", email="g@example.com")
        self.run_flow(self.fb(email="g@example.com"))
        self.assertEqual(User.objects.filter(email="g@example.com").count(), 1)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_staff_and_blocked_accounts_are_refused(self):
        staff = User.objects.create_user("staff@example.com", "x", is_staff=True)
        SocialAccount.objects.create(user=staff, provider="facebook", uid="fb-staff")
        self.run_flow(self.fb(uid="fb-staff", email="staff@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.run_flow(self.fb(uid="fb-new", email="STAFF@example.com"))  # unlinked, staff email
        self.assertNotIn("_auth_user_id", self.client.session)
        blocked = User.objects.create_user("blocked@example.com", None, is_active=False)
        SocialAccount.objects.create(user=blocked, provider="facebook", uid="222")
        self.run_flow(self.fb(uid="222", email="blocked@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_missing_email_is_refused(self):
        self.run_flow(self.fb(email=""))
        self.assertFalse(User.objects.exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_forged_state_cancel_and_bad_code_are_refused(self):
        self.client.post(reverse("accounts:social_start", args=["facebook"]))
        with patch("apps.accounts.social.requests.post") as post:
            self.client.get(reverse("accounts:social_callback", args=["facebook"]), {"code": "x", "state": "forged"})
            post.assert_not_called()  # the code is never even exchanged
        self.client.post(reverse("accounts:social_start", args=["facebook"]))
        cancelled = self.client.get(reverse("accounts:social_callback", args=["facebook"]), {"error": "access_denied"},
                                    follow=True)
        self.assertContains(cancelled, "Facebook sign-in was cancelled.")
        response, _, get = self.run_flow(self.fb(), token_status=400)
        get.assert_not_called()
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.client.get("/account/social/linkedin/callback/").status_code, 404)  # not in this branch
        self.assertEqual(self.client.get(reverse("accounts:social_start", args=["facebook"])).status_code, 405)

    def test_safe_return_address_including_checkout(self):
        response, _, _ = self.run_flow(self.fb(), next_url="https://evil.example/")
        self.assertEqual(response["Location"], reverse("accounts:dashboard"))
        self.client.logout()
        response, _, _ = self.run_flow(self.fb(), next_url="/checkout/")
        self.assertEqual(response["Location"], "/checkout/")

    def test_connect_from_a_signed_in_session_then_disconnect(self):
        user = User.objects.create_user("me@example.com", "Str0ng-pass!")
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("accounts:profile")), "Connect Facebook")
        response, _, _ = self.run_flow(self.fb(uid="777", email="other-address@example.com"), mode="connect")
        self.assertRedirects(response, reverse("accounts:profile"), fetch_redirect_response=False)
        self.assertEqual(user.social_accounts.get().uid, "777")
        self.assertContains(self.client.get(reverse("accounts:profile")), "Disconnect Facebook")
        self.client.logout()
        self.run_flow(self.fb(uid="777", email="other-address@example.com"))  # now signs straight in
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.client.post(reverse("accounts:social_disconnect", args=["facebook"]))
        self.assertFalse(user.social_accounts.exists())

    def test_connect_needs_a_signed_in_customer(self):
        start = self.client.post(reverse("accounts:social_start", args=["facebook"]), {"mode": "connect"})
        self.assertRedirects(start, reverse("accounts:login"), fetch_redirect_response=False)

    def test_cannot_connect_an_identity_that_belongs_to_someone_else(self):
        other = User.objects.create_user("other@example.com", "x")
        SocialAccount.objects.create(user=other, provider="facebook", uid="999")
        me = User.objects.create_user("me@example.com", "x")
        self.client.force_login(me)
        self.run_flow(self.fb(uid="999"), mode="connect")
        self.assertFalse(me.social_accounts.exists())

    def test_last_sign_in_method_cannot_be_removed(self):
        self.run_flow(self.fb())  # account without a password
        user = User.objects.get(email="new@example.com")
        self.client.post(reverse("accounts:social_disconnect", args=["facebook"]))
        self.assertTrue(user.social_accounts.exists())
        GoogleAccount.objects.create(user=user, sub="g-1", email="new@example.com")
        self.client.post(reverse("accounts:social_disconnect", args=["facebook"]))  # Google still works
        self.assertFalse(user.social_accounts.exists())
        self.client.post(reverse("accounts:google_disconnect"))  # but now Google is the last way in
        self.assertTrue(GoogleAccount.objects.filter(user=user).exists())

    def test_data_deletion_page_is_public(self):
        self.assertContains(self.client.get(reverse("accounts:data_deletion")), "Disconnect")


class RegistrationAndResetTests(TestCase):
    def test_register_creates_a_customer_with_a_profile(self):
        response = self.client.post(reverse("accounts:register"), {
            "first_name": "Mim", "last_name": "Akter", "email": "mim@example.com", "phone": "01712345678",
            "password1": "N3w-strong-pass!", "password2": "N3w-strong-pass!", "next": "/checkout/"})
        self.assertRedirects(response, "/checkout/", fetch_redirect_response=False)
        user = User.objects.get(email="mim@example.com")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.profile.verification_required)

    def test_password_reset_sends_a_working_link(self):
        from django.core import mail
        User.objects.create_user("a@example.com", "Str0ng-pass!")
        self.client.post(reverse("accounts:password_reset"), {"email": "a@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        link = next(w for w in mail.outbox[0].body.split() if "/password-reset/" in w)
        page = self.client.get(urlparse(link).path, follow=True)
        self.client.post(page.redirect_chain[-1][0], {"new_password1": "N3w-strong-pass!",
                                                      "new_password2": "N3w-strong-pass!"})
        self.assertTrue(User.objects.get(email="a@example.com").check_password("N3w-strong-pass!"))
