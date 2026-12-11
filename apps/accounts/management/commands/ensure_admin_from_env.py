"""Make sure the owner can open the admin panel, from environment variables set as secrets in the hosting
dashboard (never in Git):

  PREVIEW_ADMIN_EMAIL            the owner's email address
  PREVIEW_ADMIN_PASSWORD         the password to use when the account is created (or reset, below)
  PREVIEW_ADMIN_RESET_PASSWORD   optional; "true" sets the password above on the existing account. Use it once to
                                 get back in, then remove it, so later password changes in the dashboard are kept.

- No account with that email: a Super Admin account is created with that password.
- An account exists: its access is repaired (active, staff, Super Admin, all permissions). Its password is left
  unchanged unless PREVIEW_ADMIN_RESET_PASSWORD is "true". No other account is ever touched.
Passwords are never printed. Used by the Render build (deploy/render/build.sh)."""
import os

from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.dashboard.roles import SUPER_ADMIN


def _strong(password, user):
    try:
        validate_password(password, user)
    except ValidationError as exc:
        raise CommandError("PREVIEW_ADMIN_PASSWORD is too weak: " + " ".join(exc.messages))


class Command(BaseCommand):
    help = "Create or repair the owner's Super Admin account from PREVIEW_ADMIN_EMAIL / PREVIEW_ADMIN_PASSWORD."

    def handle(self, *args, **options):
        email = os.environ.get("PREVIEW_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("PREVIEW_ADMIN_PASSWORD", "")
        reset = os.environ.get("PREVIEW_ADMIN_RESET_PASSWORD", "").strip().lower() in ("1", "true", "yes")
        if not email:
            self.stdout.write("PREVIEW_ADMIN_EMAIL not set: no admin account created or checked.")
            return
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            if not password:
                self.stdout.write("PREVIEW_ADMIN_PASSWORD not set: no admin account created.")
                return
            user = User(email=email, is_staff=True, is_superuser=True)
            _strong(password, user)
            user.set_password(password)
            user.save()
            user.groups.set(Group.objects.filter(name=SUPER_ADMIN))
            self.stdout.write(self.style.SUCCESS("Super Admin account created."))
            return
        repaired = [name for name in ("is_active", "is_staff", "is_superuser") if not getattr(user, name)]
        for name in repaired:
            setattr(user, name, True)
        fields = list(repaired)
        if reset:
            if not password:
                raise CommandError("PREVIEW_ADMIN_RESET_PASSWORD is set but PREVIEW_ADMIN_PASSWORD is empty.")
            _strong(password, user)
            user.set_password(password)
            fields.append("password")
        if fields:
            user.save(update_fields=fields)
        group = Group.objects.filter(name=SUPER_ADMIN).first()
        if group and not user.groups.filter(pk=group.pk).exists():
            user.groups.add(group)
            repaired.append("Super Admin role")
        if repaired:
            self.stdout.write(self.style.SUCCESS("Admin access repaired: " + ", ".join(repaired) + "."))
        if reset:
            self.stdout.write(self.style.WARNING("Admin password reset from PREVIEW_ADMIN_PASSWORD. Remove "
                                                 "PREVIEW_ADMIN_RESET_PASSWORD now, so it is not reset again."))
        if not repaired and not reset:
            self.stdout.write("The admin account already exists and has full access (left unchanged).")
