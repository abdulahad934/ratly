"""Create the Super Admin account from two environment variables, if it does not exist yet:
PREVIEW_ADMIN_EMAIL and PREVIEW_ADMIN_PASSWORD (set as secrets in the hosting dashboard, never in Git).
An existing account is never changed, so the password can afterwards be changed in the dashboard.
Used by the Render build (deploy/render/build.sh)."""
import os

from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.dashboard.roles import SUPER_ADMIN


class Command(BaseCommand):
    help = "Create the Super Admin from PREVIEW_ADMIN_EMAIL / PREVIEW_ADMIN_PASSWORD if it does not exist."

    def handle(self, *args, **options):
        email = os.environ.get("PREVIEW_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("PREVIEW_ADMIN_PASSWORD", "")
        if not email or not password:
            self.stdout.write("PREVIEW_ADMIN_EMAIL / PREVIEW_ADMIN_PASSWORD not set: no admin account created.")
            return
        if User.objects.filter(email__iexact=email).exists():
            self.stdout.write("The admin account already exists (left unchanged).")
            return
        user = User(email=email, is_staff=True, is_superuser=True)
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError("PREVIEW_ADMIN_PASSWORD is too weak: " + " ".join(exc.messages))
        user.set_password(password)
        user.save()
        user.groups.set(Group.objects.filter(name=SUPER_ADMIN))
        self.stdout.write(self.style.SUCCESS("Super Admin account created."))
