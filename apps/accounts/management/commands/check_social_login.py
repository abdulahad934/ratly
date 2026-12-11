"""Show the state of Google, Facebook and LinkedIn sign-in and the exact callback URLs to register:

    python manage.py check_social_login [--url https://your-site.example] [--online]

--online also asks Google whether the Client ID exists and each Google URL is registered (see check_google_oauth).
Facebook and LinkedIn only show problems on a real sign-in. Secrets are never printed."""
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.urls import reverse

from apps.accounts import google, social


class Command(BaseCommand):
    help = "Show which social sign-in providers are ready and the callback URLs to register."

    def add_arguments(self, parser):
        parser.add_argument("--url", action="append", default=[], help="Site address (repeatable).")
        parser.add_argument("--online", action="store_true", help="Also check the Google settings with Google.")

    def handle(self, *args, **options):
        bases = options["url"] or [settings.SITE_URL] + [f"https://{d}" for d in getattr(settings, "CUSTOM_DOMAINS", [])]
        bases = list(dict.fromkeys(b.rstrip("/") for b in bases))
        rows = [("Google", google.problem(), reverse("accounts:google_callback"))]
        rows += [(p["label"], social.problem(code), reverse("accounts:social_callback", args=[code]))
                 for code, p in social.PROVIDERS.items()]
        for label, issue, path in rows:
            state = self.style.SUCCESS("ready") if not issue else self.style.WARNING("not ready: " + issue)
            self.stdout.write(f"{label}: {state}")
            for base in bases:
                self.stdout.write(f"    callback  {base}{path}")
        self.stdout.write(f"Data deletion page (Meta): {bases[0]}{reverse('accounts:data_deletion')}")
        if options["online"] and not rows[0][1]:
            call_command("check_google_oauth", url=bases, stdout=self.stdout)
