"""Google sign-in, end to end, against a fake Google: the real Authlib code runs (state, PKCE, ID token signature,
issuer, audience, expiry and nonce checks); only the HTTP calls to Google are answered locally."""
import base64
import hashlib
import io
import json
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import requests
from django.contrib.auth.models import Group
from django.test import Client, override_settings
from django.urls import reverse
from joserfc import jwt
from joserfc.jwk import RSAKey
from PIL import Image

from apps.accounts import google
from apps.accounts.models import GoogleAccount, User
from apps.dashboard import twofactor
from apps.dashboard.models import AdminGoogleAccess, AuditLog, LoginEvent

from .test_admin_panel import LedgerTestCase

CLIENT_ID = "1234567890-testclient.apps.googleusercontent.com"
KEY = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
OTHER_KEY = RSAKey.generate_key(2048, parameters={"kid": "test-key"})  # same kid, wrong key: a forged token
METADATA = {"issuer": "https://accounts.google.com",
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_endpoint": "https://oauth2.googleapis.com/token",
            "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
            "id_token_signing_alg_values_supported": ["RS256"]}
PICTURE = "https://lh3.googleusercontent.com/a/test-picture"


def _response(status, body, content_type="application/json"):
    r = requests.Response()
    r.status_code = status
    r._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    r.headers["Content-Type"] = content_type
    r.encoding = "utf-8"
    r._content_consumed = True  # so iter_content() reads _content
    return r


class FakeGoogle:
    def __init__(self):
        self.claims, self.nonce, self.challenge, self.verifier, self.key = {}, "", "", "", KEY
        self.token_calls = 0

    def __call__(self, session, method, url, *args, **kwargs):
        if url == google.METADATA_URL:
            return _response(200, METADATA)
        if url == METADATA["jwks_uri"]:
            return _response(200, {"keys": [KEY.as_dict(private=False)]})
        if url == METADATA["token_endpoint"]:
            self.token_calls += 1
            data = parse_qs(kwargs.get("data") if isinstance(kwargs.get("data"), str) else
                            "&".join(f"{k}={v}" for k, v in (kwargs.get("data") or {}).items()))
            self.verifier = data.get("code_verifier", [""])[0]
            now = int(time.time())
            claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "iat": now, "exp": now + 600,
                      "nonce": self.nonce, **self.claims}
            token = jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, self.key)
            return _response(200, {"access_token": "at", "token_type": "Bearer", "expires_in": 3600, "id_token": token})
        if url == PICTURE:
            out = io.BytesIO()
            Image.new("RGB", (400, 400), "#c08f32").save(out, "PNG")
            return _response(200, out.getvalue(), "image/png")
        raise AssertionError(f"Unexpected request to {url}")


@override_settings(GOOGLE_OAUTH={"client_id": CLIENT_ID, "client_secret": "test-secret"})
class GoogleTestCase(LedgerTestCase):
    def setUp(self):
        super().setUp()
        google._clients.clear()
        self.fake = FakeGoogle()
        patcher = patch("requests.Session.request", autospec=True, side_effect=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def person(self, **claims):
        return {"sub": "1001", "email": "nadia@gmail.com", "email_verified": True, "given_name": "Nadia",
                "family_name": "Rahman", "picture": PICTURE, **claims}

    def google(self, client, mode="customer", next="", state=None, **claims):
        start = client.post(reverse("accounts:google_start"), {"mode": mode, "next": next})
        self.assertEqual(start.status_code, 302)
        query = parse_qs(urlparse(start["Location"]).query)
        self.assertTrue(start["Location"].startswith(METADATA["authorization_endpoint"]))
        self.assertEqual(query["scope"], ["openid email profile"])  # nothing more: no Gmail, no Drive
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["prompt"], ["select_account"])
        self.assertEqual(query["redirect_uri"], ["http://testserver/account/google/callback/"])
        self.fake.nonce, self.fake.challenge = query["nonce"][0], query["code_challenge"][0]
        self.fake.claims = self.person(**claims)
        return client.get(reverse("accounts:google_callback"), {"code": "one-time", "state": state or query["state"][0]})

    def signed_in(self, client):
        return client.session.get("_auth_user_id")

    def last_event(self):
        return LoginEvent.objects.order_by("-id").first()


class CustomerGoogleTests(GoogleTestCase):
    def test_sign_up_creates_a_customer_with_picture_and_no_password(self):
        client = Client()
        response = self.google(client)
        self.assertRedirects(response, reverse("accounts:dashboard"), fetch_redirect_response=False)
        user = User.objects.get(email="nadia@gmail.com")
        self.assertEqual(self.signed_in(client), str(user.pk))
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.has_usable_password())
        self.assertEqual((user.first_name, user.last_name), ("Nadia", "Rahman"))
        self.assertEqual(user.google.sub, "1001")
        self.assertTrue(user.profile.avatar.name.endswith(".jpg"))
        with Image.open(user.profile.avatar.path) as avatar:
            self.assertEqual(avatar.size, (256, 256))  # re-encoded and resized, never served as uploaded
        self.assertEqual((self.last_event().success, self.last_event().detail), (True, "Google"))
        # PKCE: the code verifier sent to Google matches the challenge in the first redirect.
        digest = base64.urlsafe_b64encode(hashlib.sha256(self.fake.verifier.encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(digest, self.fake.challenge)

    def test_returning_customer_is_matched_on_google_id_not_email(self):
        self.google(Client())
        client = Client()
        self.google(client, email="nadia.new@gmail.com")  # same Google account, changed address
        self.assertEqual(User.objects.filter(email__startswith="nadia").count(), 1)
        self.assertEqual(self.signed_in(client), str(User.objects.get(email="nadia@gmail.com").pk))
        self.assertEqual(GoogleAccount.objects.get().email, "nadia.new@gmail.com")

    def test_existing_password_account_is_not_taken_over_but_can_connect(self):
        owner = User.objects.create_user("nadia@gmail.com", "pass-1234-word", first_name="N")
        client = Client()
        response = self.google(client)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(reverse("accounts:login")))
        self.assertIsNone(self.signed_in(client))
        self.assertFalse(GoogleAccount.objects.exists())
        self.assertEqual(self.last_event().detail, "Google: account exists")
        # The owner signs in with the password and connects Google from "My details".
        client.force_login(owner)
        self.assertContains(client.get(reverse("accounts:profile")), "Connect Google")
        response = self.google(client, mode="connect")
        self.assertRedirects(response, reverse("accounts:profile"), fetch_redirect_response=False)
        self.assertEqual(owner.google.sub, "1001")
        fresh = Client()
        self.google(fresh)
        self.assertEqual(self.signed_in(fresh), str(owner.pk))

    def test_unverified_email_bad_state_forged_token_and_wrong_nonce_are_refused(self):
        cases = {"unverified": dict(email_verified=False), "state": dict(state="forged-state")}
        for name, kwargs in cases.items():
            client = Client()
            self.google(client, **kwargs)
            self.assertIsNone(self.signed_in(client), name)
        self.fake.key = OTHER_KEY
        client = Client()
        self.google(client)
        self.assertIsNone(self.signed_in(client))
        self.fake.key = KEY
        client = Client()
        start = client.post(reverse("accounts:google_start"), {"mode": "customer"})
        query = parse_qs(urlparse(start["Location"]).query)
        self.fake.nonce, self.fake.claims = "replayed-nonce", self.person()
        client.get(reverse("accounts:google_callback"), {"code": "x", "state": query["state"][0]})
        self.assertIsNone(self.signed_in(client))
        self.assertFalse(User.objects.filter(email="nadia@gmail.com").exists())
        self.assertEqual(LoginEvent.objects.filter(success=False, detail__startswith="Google").count(), 4)

    def test_the_state_works_once(self):
        client = Client()
        start = client.post(reverse("accounts:google_start"), {"mode": "customer"})
        state = parse_qs(urlparse(start["Location"]).query)["state"][0]
        self.fake.nonce = parse_qs(urlparse(start["Location"]).query)["nonce"][0]
        self.fake.claims = self.person()
        client.get(reverse("accounts:google_callback"), {"code": "x", "state": state})
        client.post(reverse("accounts:logout"))
        client.get(reverse("accounts:google_callback"), {"code": "x", "state": state})
        self.assertIsNone(self.signed_in(client))

    def test_cancel_and_get_requests(self):
        client = Client()
        self.assertEqual(client.get(reverse("accounts:google_start")).status_code, 405)  # the button posts
        response = client.get(reverse("accounts:google_callback"), {"error": "access_denied"})
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.signed_in(client))

    def test_google_only_customer_sets_a_password_before_disconnecting(self):
        client = Client()
        self.google(client)
        client.post(reverse("accounts:google_disconnect"))
        self.assertTrue(GoogleAccount.objects.exists())
        self.assertContains(client.get(reverse("accounts:password")), "Set a password")
        client.post(reverse("accounts:password"), {"new_password1": "Long-pass-2026!", "new_password2": "Long-pass-2026!"})
        self.assertIsNotNone(self.signed_in(client))
        client.post(reverse("accounts:google_disconnect"))
        self.assertFalse(GoogleAccount.objects.exists())
        self.assertTrue(Client().login(username="nadia@gmail.com", password="Long-pass-2026!"))

    def test_buttons_show_only_when_configured(self):
        for name in ("accounts:login", "accounts:register"):
            self.assertContains(self.client.get(reverse(name)), "Continue with Google")
        self.assertContains(self.client.get(reverse("dashboard:login")), 'class="gsi"')
        with self.settings(GOOGLE_OAUTH={"client_id": "", "client_secret": ""}):
            for name in ("accounts:login", "accounts:register"):
                self.assertNotContains(self.client.get(reverse(name)), "Continue with Google")
            self.assertContains(self.client.get(reverse("dashboard:login")), "pending configuration")
            response = self.client.post(reverse("accounts:google_start"), {"mode": "customer"})
            self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)


class AdminGoogleTests(GoogleTestCase):
    def approve(self, member, on=True):
        admin = Client()
        admin.force_login(self.admin)
        role = "Super Admin" if member.is_superuser else member.groups.first().name
        response = admin.post(reverse("dashboard:staff_edit", args=[member.pk]), {
            "email": member.email, "first_name": "", "last_name": "", "role": role, "is_active": "on",
            **({"google": "on"} if on else {})})
        self.assertRedirects(response, reverse("dashboard:staff"), fetch_redirect_response=False)

    def test_unknown_google_account_gets_no_access_and_no_account(self):
        client = Client()
        response = self.google(client, mode="admin", email="stranger@gmail.com", sub="9")
        self.assertRedirects(response, reverse("dashboard:login"), fetch_redirect_response=False)
        self.assertIsNone(self.signed_in(client))
        self.assertFalse(User.objects.filter(email="stranger@gmail.com").exists())
        self.assertEqual(self.last_event().detail, "Google: not staff")

    def test_customer_cannot_use_admin_google(self):
        self.google(Client())  # a customer account created with Google
        client = Client()
        self.google(client, mode="admin")
        self.assertIsNone(self.signed_in(client))
        self.assertFalse(User.objects.get(email="nadia@gmail.com").is_staff)  # never promoted

    def test_staff_needs_super_admin_approval_which_can_be_revoked(self):
        staff = self.member("Order Manager", "nadia@gmail.com")
        client = Client()
        self.google(client, mode="admin")
        self.assertIsNone(self.signed_in(client))
        self.assertEqual(self.last_event().detail, "Google: not approved")
        # Also refused from the shop's Google button: a staff session must follow the admin rules.
        client = Client()
        self.google(client)
        self.assertIsNone(self.signed_in(client))

        self.approve(staff)
        self.assertTrue(AdminGoogleAccess.objects.filter(user=staff, approved_by=self.admin).exists())
        self.assertTrue(AuditLog.objects.filter(action="google_approve", object_id=str(staff.pk)).exists())
        client = Client()
        response = self.google(client, mode="admin", next="/dashboard/orders/")
        self.assertRedirects(response, "/dashboard/orders/", fetch_redirect_response=False)
        self.assertEqual(self.signed_in(client), str(staff.pk))
        self.assertEqual(client.get(reverse("dashboard:orders")).status_code, 200)
        staff.refresh_from_db()
        self.assertEqual(list(staff.groups.values_list("name", flat=True)), ["Order Manager"])  # role unchanged
        self.assertFalse(staff.is_superuser)

        self.approve(staff, on=False)
        self.assertTrue(AuditLog.objects.filter(action="google_revoke").exists())
        client = Client()
        self.google(client, mode="admin")
        self.assertIsNone(self.signed_in(client))

    def test_other_google_account_with_a_different_email_is_refused(self):
        staff = self.member("Order Manager", "nadia@gmail.com")
        self.approve(staff)
        client = Client()
        self.google(client, mode="admin", email="someone.else@gmail.com", sub="77")
        self.assertIsNone(self.signed_in(client))

    def test_two_step_code_still_required_and_removal_revokes(self):
        staff = self.member("Order Manager", "nadia@gmail.com")
        secret = twofactor.start_setup(staff)
        twofactor.confirm_setup(staff, twofactor.code_at(secret, int(time.time()) // 30))
        self.approve(staff)
        client = Client()
        response = self.google(client, mode="admin")
        self.assertRedirects(response, reverse("accounts:login_verify"), fetch_redirect_response=False)
        self.assertIsNone(self.signed_in(client))
        admin = Client()
        admin.force_login(self.admin)
        admin.post(reverse("dashboard:staff_remove", args=[staff.pk]))
        self.assertFalse(AdminGoogleAccess.objects.filter(user=staff).exists())

    def test_staff_list_shows_google_status(self):
        staff = self.member("Order Manager", "nadia@gmail.com")
        self.approve(staff)
        admin = Client()
        admin.force_login(self.admin)
        self.assertContains(admin.get(reverse("dashboard:staff")), "Approved")
        self.assertTrue(Group.objects.filter(name="Super Admin").exists())


class GoogleSettingsCheckTests(GoogleTestCase):
    """Bad settings switch Google off with a clear reason instead of sending people to Google's error page."""

    def test_wrong_or_half_entered_settings_are_explained_not_used(self):
        from apps.accounts import google
        cases = {
            ("my-project-123", "GOCSPX-x"): "not a Google OAuth Client ID",
            (CLIENT_ID, ""): "GOOGLE_CLIENT_SECRET is empty",
            ("", "GOCSPX-x"): "GOOGLE_CLIENT_ID is empty",
            (CLIENT_ID, CLIENT_ID): "holds the Client ID",
        }
        for (cid, secret), text in cases.items():
            with self.settings(GOOGLE_OAUTH={"client_id": cid, "client_secret": secret}):
                self.assertIn(text, google.problem())
                self.assertFalse(google.configured())
                page = self.client.get(reverse("dashboard:login"))
                self.assertContains(page, text)
                self.assertNotContains(page, 'class="gsi"')
                self.assertNotContains(self.client.get(reverse("accounts:login")), "Continue with Google")
        # Quotes or spaces pasted around the values are removed, not sent to Google.
        with self.settings(GOOGLE_OAUTH={"client_id": f' "{CLIENT_ID}" ', "client_secret": " 'test-secret' "}):
            self.assertEqual(google.credentials(), (CLIENT_ID, "test-secret"))
            self.assertTrue(google.configured())

    def test_checker_command_reports_googles_answer_without_the_secret(self):
        from io import StringIO
        from unittest.mock import MagicMock, patch
        from django.core.management import CommandError, call_command
        error = MagicMock(status_code=302, text="", headers={
            "Location": "https://accounts.google.com/signin/oauth/error?authError=Cg5pbnZhbGlkX2NsaWVudA%3D%3D"})
        out = StringIO()
        with patch("apps.accounts.management.commands.check_google_oauth.requests.get", return_value=error):
            with self.assertRaises(CommandError):
                call_command("check_google_oauth", url=["https://shop.example"], stdout=out)
        self.assertIn("https://shop.example/account/google/callback/", out.getvalue())
        self.assertIn("invalid_client", out.getvalue())
        self.assertNotIn("test-secret", out.getvalue())
        fine = MagicMock(status_code=302, text="", headers={"Location": "https://accounts.google.com/v3/signin/x"})
        out = StringIO()
        with patch("apps.accounts.management.commands.check_google_oauth.requests.get", return_value=fine):
            call_command("check_google_oauth", url=["https://shop.example"], stdout=out)
        self.assertIn("accepts this Client ID", out.getvalue())
