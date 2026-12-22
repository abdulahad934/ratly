"""Sign-in settings: reading .env, each button on its own, and the check_sign_in command.
Run with: python manage.py test tests.test_sign_in_setup"""
import os
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from config import env_file

OFF = {"GOOGLE_OAUTH": {"client_id": "", "client_secret": ""}, "FACEBOOK_OAUTH": {"client_id": "", "client_secret": ""},
       "SMS": {"api_url": "https://sms.example/api", "api_key": "", "sender_id": "", "code_daily_limit": 300}}
GOOGLE = {"GOOGLE_OAUTH": {"client_id": "a1.apps.googleusercontent.com", "client_secret": "hidden-google"}}
FACEBOOK = {"FACEBOOK_OAUTH": {"client_id": "hidden-app-id", "client_secret": "hidden-facebook"}}
SMS = {"SMS": {**OFF["SMS"], "api_key": "hidden-sms", "sender_id": "SHOP"}}


class EnvFileTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / ".env"
        patcher = patch.dict(os.environ, {"T_SHELL": "shell", "T_BLANK": "", env_file.NAMES: "", "RUN_MAIN": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_shell_wins_even_when_empty_and_the_difference_is_reported(self):
        self.path.write_text("\ufeffT_FIRST=1\nT_SHELL=file\nT_BLANK='file'\n", encoding="utf-8")  # saved by Notepad
        env_file.load(self.path)
        self.assertEqual([os.environ[k] for k in ("T_FIRST", "T_SHELL", "T_BLANK")], ["1", "shell", ""])
        self.assertTrue(env_file.outside(self.path, "T_SHELL") and env_file.outside(self.path, "T_BLANK"))
        self.assertFalse(env_file.outside(self.path, "T_FIRST"))

    def test_a_restarted_server_reads_the_edited_file(self):
        self.path.write_text("T_KEY=\nT_ROTATED=old\nT_GONE=x\nT_SHELL=file\n")
        env_file.load(self.path)
        self.path.write_text("T_KEY=now\nT_ROTATED=new\nT_SHELL=file2\n")
        os.environ["RUN_MAIN"] = "true"  # what runserver sets in the process it restarts
        env_file.load(self.path)
        self.assertEqual([os.environ.get(k) for k in ("T_KEY", "T_ROTATED", "T_GONE", "T_SHELL")],
                         ["now", "new", None, "shell"])


class ButtonTests(TestCase):
    def buttons(self):
        page = self.client.get(reverse("core:home")).content.decode()
        return (f'action="{reverse("accounts:google_start")}"' in page,
                f'action="{reverse("accounts:social_start", args=["facebook"])}"' in page,
                '<button class="auth-pop__main">Send code by SMS' in page)

    def test_each_button_needs_only_its_own_settings(self):
        for conf, expected in (({}, (False, False, False)), (GOOGLE, (True, False, False)),
                               (FACEBOOK, (False, True, False)), (SMS, (False, False, True))):
            with self.settings(**{**OFF, **conf}):
                self.assertEqual(self.buttons(), expected, list(conf))

    def test_tests_never_hold_the_real_accounts(self):
        self.assertEqual([settings.GOOGLE_OAUTH["client_secret"], settings.FACEBOOK_OAUTH["client_secret"],
                          settings.SMS["api_key"]], ["", "", ""])


class CheckCommandTests(TestCase):
    def check(self, conf, **options):
        out = StringIO()
        with self.settings(**{**OFF, **conf}):
            call_command("check_sign_in", stdout=out, **options)
        return out.getvalue()

    def test_says_present_or_missing_and_never_a_value(self):
        text = self.check({})
        self.assertEqual(text.count("NOT AVAILABLE"), 3)
        self.assertEqual(text.count("Missing"), 6)
        text = self.check({**GOOGLE, **FACEBOOK, **SMS})
        self.assertEqual((text.count("ACTIVE"), text.count("Present")), (3, 6))
        self.assertNotIn("hidden", text)
        self.assertNotIn("a1.apps", text)
        self.assertIn("http://127.0.0.1:8000/account/google/callback/", text)
        self.assertIn("http://localhost:8000/account/social/facebook/callback/", text)

    def test_online_answers(self):
        for error, words in (("invalid_grant", "Google says: accepted"), ("invalid_client", "wrong ID or secret")):
            with patch("requests.post", return_value=MagicMock(json=lambda: {"error": error})):
                self.assertIn(words, self.check(GOOGLE, online=True))
        with patch("requests.post", side_effect=requests.ConnectionError("hidden")):
            text = self.check(FACEBOOK, online=True)
        self.assertIn("could not be asked (ConnectionError)", text)
        self.assertNotIn("hidden", text)


class FacebookLogTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_a_failed_request_does_not_write_the_token_to_the_log(self):
        with self.settings(**FACEBOOK):
            start = self.client.post(reverse("accounts:social_start", args=["facebook"]), {"popup_back": "/"})
            state = start["Location"].split("state=")[1].split("&")[0]
            token = MagicMock(status_code=200, content=b"x", json=lambda: {"access_token": "hidden-token"})
            broken = requests.HTTPError("400 for url: https://graph.facebook.com/me?access_token=hidden-token")
            with patch("apps.accounts.social.requests.post", return_value=token), \
                    patch("apps.accounts.social.requests.get", side_effect=broken) as get, \
                    self.assertLogs("apps.accounts.social", "WARNING") as logs:
                self.client.get(reverse("accounts:social_callback", args=["facebook"]), {"code": "c", "state": state})
        self.assertNotIn("hidden", "".join(logs.output))
        self.assertNotIn("access_token", get.call_args.kwargs["params"])  # sent in a header instead
