"""Why is a sign-in button active or not? Prints Present or Missing, never a value.

    python manage.py check_sign_in            what Django loaded, and the addresses to register
    python manage.py check_sign_in --online   also asks Google and Facebook whether they accept the ID and secret
"""
import sys

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.urls import reverse

from apps.accounts import google, phone, social
from config import env_file

HOSTS = ("http://127.0.0.1:8000", "http://localhost:8000")


def ask_google(conf):
    """A made-up code: a good ID and secret get "invalid_grant", bad ones "invalid_client"."""
    answer = requests.post("https://oauth2.googleapis.com/token", timeout=10, data={
        "grant_type": "authorization_code", "code": "not-a-real-code", "client_id": conf["client_id"],
        "client_secret": conf["client_secret"],
        "redirect_uri": HOSTS[0] + reverse("accounts:google_callback")}).json().get("error")
    return {"invalid_grant": "accepted", "redirect_uri_mismatch": "accepted, but the redirect URI is not registered",
            "invalid_client": "REFUSED: wrong ID or secret"}.get(answer, f"unexpected answer ({answer})")


def ask_facebook(conf):
    answer = requests.post(social._graph("/oauth/access_token"), timeout=10, data={
        "grant_type": "client_credentials", "client_id": conf["client_id"], "client_secret": conf["client_secret"]})
    return "accepted" if answer.status_code == 200 else f"REFUSED: wrong App ID or secret (HTTP {answer.status_code})"


class Command(BaseCommand):
    help = "Shows which sign-in settings are present (never their values) and the callback addresses to register."

    def add_arguments(self, parser):
        parser.add_argument("--online", action="store_true", help="Ask Google and Facebook if the ID and secret work.")

    def handle(self, *args, online=False, **options):
        path, say = settings.BASE_DIR / ".env", self.stdout.write
        say(f"Python    {sys.executable}\nSettings  {settings.SETTINGS_MODULE}\n"
            f".env      {path} ({'found' if path.exists() else 'NOT FOUND'})")
        if settings.PREVIEW_MODE:
            say("PREVIEW_MODE is on: SMS is switched off on purpose.")
        facebook, callback = settings.FACEBOOK_OAUTH, reverse("accounts:social_callback", args=["facebook"])
        for title, ready, values, ask, notes in (
            ("Google", google.configured(), {"GOOGLE_CLIENT_ID": settings.GOOGLE_OAUTH["client_id"],
                                             "GOOGLE_CLIENT_SECRET": settings.GOOGLE_OAUTH["client_secret"]},
             lambda: ask_google(settings.GOOGLE_OAUTH),
             [f"Redirect URI: {host}{reverse('accounts:google_callback')}" for host in HOSTS]),
            ("Facebook", social.configured("facebook"), {"FACEBOOK_APP_ID": facebook["client_id"],
                                                         "FACEBOOK_APP_SECRET": facebook["client_secret"]},
             lambda: ask_facebook(facebook),
             [f"Callback: {HOSTS[1]}{callback} (open the shop at {HOSTS[1]}/ for Facebook)"]),
            ("Phone (SMS)", phone.ready(), {"SMS_API_KEY": settings.SMS["api_key"],
                                            "SMS_SENDER_ID": settings.SMS["sender_id"]}, None,
             [f"Gateway: {settings.SMS['api_url'].partition('?')[0]}"]),
        ):
            say(f"\n{title}: button {'ACTIVE' if ready else 'NOT AVAILABLE'}")
            for name, value in values.items():
                old = " (set outside .env, for example by an old terminal, and used instead of the file)"
                say(f"  {name}: {'Present' if value else 'Missing'}{old if env_file.outside(path, name) else ''}")
            for note in notes:
                say(f"  {note}")
            if title == "Google" and ready and not values["GOOGLE_CLIENT_ID"].endswith(".apps.googleusercontent.com"):
                say("  GOOGLE_CLIENT_ID does not look right: it should end with .apps.googleusercontent.com")
            if online and ready and ask:
                try:
                    say(f"  {title} says: {ask()}")
                except (requests.RequestException, ValueError) as exc:
                    say(f"  {title} could not be asked ({exc.__class__.__name__})")
