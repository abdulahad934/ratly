"""Facebook and LinkedIn sign-in, end to end, against a fake provider (no network): state check, code exchange,
account creation, no take-over of existing accounts, staff refused, connect/disconnect. Also "Remember me".
Run with: python manage.py test"""
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import GoogleAccount, SocialAccount, User
from apps.dashboard.models import LoginEvent

KEYS = {"FACEBOOK_OAUTH": {"client_id": "1234567890", "client_secret": "fb-secret", "version": "v21.0"},
        "LINKEDIN_OAUTH": {"client_id": "li-app", "client_secret": "li-secret"}}


def reply(status=200, data=None):
    response = MagicMock(status_code=status, content=b"x")
    response.json.return_value = data or {}
    response.raise_for_status.side_effect = None if status < 400 else Exception("HTTP error")
    return response


@override_settings(**KEYS)
class SocialFlowTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # the rate limits count per address, and every test comes from the same one

    def run_flow(self, provider, profile, mode="customer", client=None, token_status=200, next_url=""):
        client = client or self.client
        start = client.post(reverse("accounts:social_start", args=[provider]), {"mode": mode, "next": next_url})
        self.assertEqual(start.status_code, 302)
        query = parse_qs(urlparse(start["Location"]).query)
        state = query["state"][0]
        self.assertTrue(query["redirect_uri"][0].endswith(f"/account/social/{provider}/callback/"))
        token = reply(token_status, {"access_token": "tok"} if token_status == 200 else {"error": "bad"})
        with patch("apps.accounts.social.requests.post", return_value=token) as post, \
                patch("apps.accounts.social.requests.get", return_value=reply(200, profile)) as get:
            response = client.get(reverse("accounts:social_callback", args=[provider]), {"code": "c0de", "state": state})
        return response, post, get

    def fb(self, uid="111", email="new@example.com"):
        return {"id": uid, "email": email, "first_name": "Rafi", "last_name": "Khan"}

    def li(self, uid="li-1", email="li@example.com", verified=True):
        return {"sub": uid, "email": email, "email_verified": verified, "given_name": "Nadia", "family_name": "Ali"}

    def test_buttons_appear_only_for_configured_providers(self):
        page = self.client.get(reverse("accounts:login"))
        self.assertContains(page, "Continue with Facebook")
        self.assertContains(page, "Continue with LinkedIn")
        self.assertContains(page, "Or continue with")
        self.assertContains(self.client.get(reverse("accounts:register")), "Continue with LinkedIn")
        with self.settings(FACEBOOK_OAUTH={"client_id": "", "client_secret": ""}):
            self.assertNotContains(self.client.get(reverse("accounts:login")), "Continue with Facebook")
            response = self.client.post(reverse("accounts:social_start", args=["facebook"]))
            self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)

    def test_new_facebook_user_gets_a_customer_account_and_is_signed_in(self):
        response, post, get = self.run_flow("facebook", self.fb())
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)
        user = User.objects.get(email="new@example.com")
        self.assertFalse(user.is_staff or user.is_superuser or user.has_usable_password())
        self.assertEqual((user.first_name, user.social_accounts.get().provider), ("Rafi", "facebook"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(post.call_args.kwargs["data"]["client_secret"], "fb-secret")  # server-to-server only
        self.assertIn("appsecret_proof", get.call_args.kwargs["params"])
        self.assertTrue(LoginEvent.objects.filter(user=user, success=True, detail="Facebook").exists())

    def test_second_sign_in_uses_the_same_account(self):
        self.run_flow("linkedin", self.li())
        self.client.logout()
        self.run_flow("linkedin", self.li(email="changed@example.com"))
        self.assertEqual(User.objects.filter(social_accounts__uid="li-1").count(), 1)
        self.assertEqual(SocialAccount.objects.get(uid="li-1").email, "changed@example.com")

    def test_existing_password_account_is_never_taken_over(self):
        owner = User.objects.create_user("owner@example.com", "Str0ng-pass!")
        response, _, _ = self.run_flow("facebook", self.fb(email="OWNER@example.com"))
        self.assertIn(reverse("accounts:login"), response["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertEqual(User.objects.filter(email__iexact="owner@example.com").count(), 1)
        self.assertTrue(LoginEvent.objects.filter(user=owner, success=False, detail="Facebook: account exists").exists())

    def test_staff_and_blocked_accounts_are_refused(self):
        staff = User.objects.create_user("staff@example.com", "x", is_staff=True)
        SocialAccount.objects.create(user=staff, provider="linkedin", uid="li-staff")
        self.run_flow("linkedin", self.li(uid="li-staff", email="staff@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)
        blocked = User.objects.create_user("blocked@example.com", None, is_active=False)
        SocialAccount.objects.create(user=blocked, provider="facebook", uid="222")
        self.run_flow("facebook", self.fb(uid="222", email="blocked@example.com"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unverified_or_missing_email_is_refused(self):
        self.run_flow("linkedin", self.li(verified=False))
        self.run_flow("facebook", self.fb(email=""))
        self.assertFalse(User.objects.filter(email__in=["li@example.com", ""]).exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_forged_state_cancel_and_bad_code_are_refused(self):
        self.client.post(reverse("accounts:social_start", args=["facebook"]))
        with patch("apps.accounts.social.requests.post") as post:
            self.client.get(reverse("accounts:social_callback", args=["facebook"]), {"code": "x", "state": "forged"})
            post.assert_not_called()  # the code is never even exchanged
        self.client.post(reverse("accounts:social_start", args=["facebook"]))
        cancelled = self.client.get(reverse("accounts:social_callback", args=["facebook"]), {"error": "access_denied"})
        self.assertRedirects(cancelled, reverse("accounts:login"), fetch_redirect_response=False)
        response, _, get = self.run_flow("linkedin", self.li(), token_status=400)
        get.assert_not_called()
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.client.get("/account/social/twitter/callback/").status_code, 404)
        self.assertEqual(self.client.get(reverse("accounts:social_start", args=["facebook"])).status_code, 405)

    def test_state_from_one_provider_cannot_be_used_for_another(self):
        start = self.client.post(reverse("accounts:social_start", args=["facebook"]))
        state = parse_qs(urlparse(start["Location"]).query)["state"][0]
        with patch("apps.accounts.social.requests.post") as post:
            self.client.get(reverse("accounts:social_callback", args=["linkedin"]), {"code": "x", "state": state})
            post.assert_not_called()

    def test_unsafe_next_address_is_ignored(self):
        response, _, _ = self.run_flow("facebook", self.fb(), next_url="https://evil.example/")
        self.assertEqual(response["Location"], reverse("accounts:dashboard"))
        self.client.logout()
        response, _, _ = self.run_flow("facebook", self.fb(), next_url="/cart/")
        self.assertEqual(response["Location"], "/cart/")

    def test_connect_then_disconnect_from_my_details(self):
        user = User.objects.create_user("me@example.com", "Str0ng-pass!")
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("accounts:profile")), "Connect LinkedIn")
        response, _, _ = self.run_flow("linkedin", self.li(email="work@example.com"), mode="connect")
        self.assertRedirects(response, reverse("accounts:profile"), fetch_redirect_response=False)
        self.assertEqual(user.social_accounts.get().email, "work@example.com")
        self.assertContains(self.client.get(reverse("accounts:profile")), "Disconnect LinkedIn")
        self.client.logout()
        self.run_flow("linkedin", self.li(email="work@example.com"))  # now signs straight in
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.client.post(reverse("accounts:social_disconnect", args=["linkedin"]))
        self.assertFalse(user.social_accounts.exists())

    def test_cannot_connect_an_identity_that_belongs_to_someone_else(self):
        other = User.objects.create_user("other@example.com", "x")
        SocialAccount.objects.create(user=other, provider="facebook", uid="999")
        me = User.objects.create_user("me@example.com", "x")
        self.client.force_login(me)
        self.run_flow("facebook", self.fb(uid="999"), mode="connect")
        self.assertFalse(me.social_accounts.exists())

    def test_last_sign_in_method_cannot_be_removed(self):
        self.run_flow("facebook", self.fb())  # account without a password
        user = User.objects.get(email="new@example.com")
        self.client.post(reverse("accounts:social_disconnect", args=["facebook"]))
        self.assertTrue(user.social_accounts.exists())
        GoogleAccount.objects.create(user=user, sub="g-1", email="new@example.com")
        self.client.post(reverse("accounts:social_disconnect", args=["facebook"]))  # Google still works
        self.assertFalse(user.social_accounts.exists())
        self.client.post(reverse("accounts:google_disconnect"))  # but now Google is the last way in
        self.assertTrue(GoogleAccount.objects.filter(user=user).exists())

    def test_verified_email_on_both_sides_joins_the_existing_account(self):
        from apps.accounts.verification import mark_verified
        owner = User.objects.create_user("li@example.com", "Str0ng-pass!")
        mark_verified(owner)
        self.run_flow("linkedin", self.li())
        self.assertEqual(int(self.client.session["_auth_user_id"]), owner.pk)
        self.assertEqual(owner.social_accounts.get().provider, "linkedin")
        self.assertEqual(User.objects.filter(email__iexact="li@example.com").count(), 1)

    def test_unconfirmed_password_account_is_not_joined_even_with_a_verified_provider_email(self):
        User.objects.create_user("li@example.com", "Str0ng-pass!")  # could have been registered by someone else
        self.run_flow("linkedin", self.li())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    def test_facebook_never_joins_automatically_because_it_does_not_confirm_emails(self):
        from apps.accounts.verification import mark_verified
        owner = User.objects.create_user("new@example.com", "Str0ng-pass!")
        mark_verified(owner)
        self.run_flow("facebook", self.fb())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(SocialAccount.objects.exists())

    def test_account_made_with_one_provider_joins_another_with_the_same_verified_email(self):
        GoogleAccount.objects.create(user=User.objects.create_user("li@example.com", None), sub="g-9",
                                     email="li@example.com")  # Google-only account: no password
        self.run_flow("linkedin", self.li())
        user = User.objects.get(email="li@example.com")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertTrue(user.social_accounts.filter(provider="linkedin").exists())

    def test_settings_problems_are_explained(self):
        from apps.accounts import social
        with self.settings(FACEBOOK_OAUTH={"client_id": "my-app-name", "client_secret": "x"}):
            self.assertIn("numeric App ID", social.problem("facebook"))
            self.assertNotContains(self.client.get(reverse("accounts:login")), "Continue with Facebook")
        with self.settings(LINKEDIN_OAUTH={"client_id": " 'li-app' ", "client_secret": "\"li-secret\" "}):
            self.assertEqual(social.credentials("linkedin"), ("li-app", "li-secret"))

    def test_data_deletion_page_is_public(self):
        self.assertContains(self.client.get(reverse("accounts:data_deletion")), "Disconnect")


class RememberMeTests(TestCase):
    def setUp(self):
        User.objects.create_user("a@example.com", "Str0ng-pass!")

    def test_remember_me_keeps_the_session_and_unticked_ends_it_with_the_browser(self):
        page = self.client.get(reverse("accounts:login"))
        self.assertContains(page, "Remember me")
        self.assertContains(page, "Forgot password?")
        self.client.post(reverse("accounts:login"), {"username": "a@example.com", "password": "Str0ng-pass!",
                                                     "remember": "on"})
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.client.logout()
        self.client.post(reverse("accounts:login"), {"username": "a@example.com", "password": "Str0ng-pass!"})
        self.assertIn("_auth_user_id", self.client.session)
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_sign_out_needs_a_post_and_ends_the_session(self):
        self.client.post(reverse("accounts:login"), {"username": "a@example.com", "password": "Str0ng-pass!"})
        self.client.post(reverse("accounts:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_reset_sends_a_working_link(self):
        from django.core import mail
        self.client.post(reverse("accounts:password_reset"), {"email": "a@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        link = next(w for w in mail.outbox[0].body.split() if "/password-reset/" in w)
        page = self.client.get(urlparse(link).path, follow=True)
        self.assertContains(page, "Choose a new password")
        self.client.post(page.redirect_chain[-1][0], {"new_password1": "N3w-strong-pass!",
                                                      "new_password2": "N3w-strong-pass!"})
        self.assertTrue(User.objects.get(email="a@example.com").check_password("N3w-strong-pass!"))
