"""Check the Google sign-in settings against Google itself, before anyone presses the button:

    python manage.py check_google_oauth [--url https://your-site.example]

It prints the exact redirect URIs this site sends to Google, checks the Client ID's format, then asks Google's
authorisation page (no sign-in, nothing stored) whether:
  - the OAuth client exists          (otherwise Google shows "Error 401: invalid_client, client not found")
  - each redirect URI is registered  (otherwise "Error 400: redirect_uri_mismatch")
The client secret is never printed or sent; a wrong secret only shows up on a real sign-in.
"""
import base64
import re

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from apps.accounts.google import SCOPES, credentials, problem

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"


def google_verdict(client_id, redirect_uri):
    """Ask Google's authorisation page about this client and redirect URI. Returns (ok, message)."""
    response = requests.get(AUTH_URL, allow_redirects=False, timeout=15, params={
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPES})
    location = response.headers.get("Location", "")
    if "/signin/oauth/error" not in location and response.status_code in (200, 302):
        return True, "accepted by Google"
    detail = location + response.text[:4000]
    match = re.search(r"authError=([A-Za-z0-9_\-%]+)", location)
    if match:
        token = match.group(1).replace("%3D", "=")
        try:
            detail += base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("latin-1")
        except ValueError:
            pass
    if "invalid_client" in detail:
        return False, ("Error 401 invalid_client: Google has no OAuth client with this Client ID (deleted, from "
                       "another Google account, or copied wrongly).")
    if "redirect_uri_mismatch" in detail:
        return False, "Error 400 redirect_uri_mismatch: add this exact URI under Authorized redirect URIs."
    return False, f"Google refused the request (HTTP {response.status_code})."


class Command(BaseCommand):
    help = "Check GOOGLE_CLIENT_ID and the redirect URIs against Google (the secret is never printed)."

    def add_arguments(self, parser):
        parser.add_argument("--url", action="append", default=[],
                            help="Site address to check (repeatable). Default: SITE_URL and the custom domains.")

    def handle(self, *args, **options):
        client_id, _ = credentials()
        issue = problem()
        path = reverse("accounts:google_callback")
        bases = options["url"] or [settings.SITE_URL] + [f"https://{d}" for d in getattr(settings, "CUSTOM_DOMAINS", [])]
        if settings.DEBUG and not options["url"]:
            bases += ["http://127.0.0.1:8000", "http://localhost:8000"]
        uris = list(dict.fromkeys(b.rstrip("/") + path for b in bases))
        self.stdout.write("Redirect URIs this site uses (each must be listed in Google Cloud exactly like this):")
        for uri in uris:
            self.stdout.write(f"  {uri}")
        if issue:
            raise CommandError(issue)
        shown = client_id[:6] + "…" + client_id[-31:]
        self.stdout.write(f"Client ID: {shown} (format OK)")
        failed = False
        for uri in uris:
            try:
                ok, message = google_verdict(client_id, uri)
            except requests.RequestException as exc:
                raise CommandError(f"Google could not be reached: {exc.__class__.__name__}")
            failed |= not ok
            self.stdout.write((self.style.SUCCESS("  OK    ") if ok else self.style.ERROR("  FAIL  ")) + f"{uri}: {message}")
            if not ok and "invalid_client" in message:
                break
        if failed:
            raise CommandError("Google sign-in settings need fixing (see above).")
        self.stdout.write(self.style.SUCCESS("Google accepts this Client ID and every redirect URI. A real sign-in is "
                                             "still the final test (it also checks the secret)."))
