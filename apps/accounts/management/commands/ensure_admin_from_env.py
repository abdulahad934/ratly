"""Make sure the owner can open the admin panel, from environment variables set as secrets in the hosting
dashboard (never in Git):

  PREVIEW_ADMIN_EMAIL            the owner's email address
  PREVIEW_ADMIN_PASSWORD         the password to use when the account is created (or reset, below)
  PREVIEW_ADMIN_RESET_PASSWORD   optional; "true" sets the password above on the existing account. Use it once to
                                 get back in, then remove it, so later password changes in the dashboard are kept.

- No account with that email: a Super Admin account is created with that password.
- An account exists: its access is repaired (active, staff, Super Admin, all permissions). Its password is left
  unchanged unless PREVIEW_ADMIN_RESET_PASSWORD is "true". No other account is ever touched.
Spaces or line breaks pasted around the values are removed. A weak password is reported, not fatal, so the
deploy still goes live. At the end a short report (never the password) shows, on the real database, whether
signing in with PREVIEW_ADMIN_EMAIL and PREVIEW_ADMIN_PASSWORD works.
Used by the Render build (deploy/render/build.sh)."""
import os

from django.contrib.auth import authenticate
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand

from apps.accounts.models import User
from apps.dashboard.roles import SUPER_ADMIN


def _weakness(password, user):
    """"" when the password passes the site's password rules, otherwise why not."""
    try:
        validate_password(password, user)
    except ValidationError as exc:
        return " ".join(exc.messages)
    return ""


class Command(BaseCommand):
    help = "Create or repair the owner's Super Admin account from PREVIEW_ADMIN_EMAIL / PREVIEW_ADMIN_PASSWORD."

    def handle(self, *args, **options):
        email = os.environ.get("PREVIEW_ADMIN_EMAIL", "").strip().strip("'\"").strip().lower()
        raw = os.environ.get("PREVIEW_ADMIN_PASSWORD", "")
        password = raw.strip()
        reset = os.environ.get("PREVIEW_ADMIN_RESET_PASSWORD", "").strip().strip("'\"").lower() in ("1", "true", "yes")
        commit = os.environ.get("RENDER_GIT_COMMIT", "")[:7]
        say = self.stdout.write
        say(f"== Admin account check{f' (commit {commit})' if commit else ''}")
        if not email:
            say("PREVIEW_ADMIN_EMAIL not set: no admin account created or checked.")
            return
        if raw != password:
            say(self.style.WARNING("Spaces or line breaks around PREVIEW_ADMIN_PASSWORD were ignored."))
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            if not password:
                say("PREVIEW_ADMIN_PASSWORD not set: no admin account created.")
                return
            weak = _weakness(password, User(email=email))
            if weak:
                say(self.style.ERROR("ADMIN ACCOUNT NOT CREATED: PREVIEW_ADMIN_PASSWORD is too weak. " + weak))
                return
            user = User(email=email, is_staff=True, is_superuser=True)
            user.set_password(password)
            user.save()
            user.groups.set(Group.objects.filter(name=SUPER_ADMIN))
            say(self.style.SUCCESS("Super Admin account created."))
        else:
            self._repair(user, password, reset)
        self._report(user, email, password)

    def _repair(self, user, password, reset):
        say = self.stdout.write
        repaired = [name for name in ("is_active", "is_staff", "is_superuser") if not getattr(user, name)]
        for name in repaired:
            setattr(user, name, True)
        fields = list(repaired)
        if reset:
            weak = _weakness(password, user) if password else "PREVIEW_ADMIN_PASSWORD is empty."
            if weak:
                say(self.style.ERROR("PASSWORD NOT RESET: " + weak + " Choose a longer, less common password in "
                                     "Render and deploy again."))
            else:
                user.set_password(password)
                fields.append("password")
        if fields:
            user.save(update_fields=fields)
        group = Group.objects.filter(name=SUPER_ADMIN).first()
        if group and not user.groups.filter(pk=group.pk).exists():
            user.groups.add(group)
            repaired.append("Super Admin role")
        if repaired:
            say(self.style.SUCCESS("Admin access repaired: " + ", ".join(repaired) + "."))
        if "password" in fields:
            say(self.style.WARNING("Admin password reset from PREVIEW_ADMIN_PASSWORD. Remove "
                                   "PREVIEW_ADMIN_RESET_PASSWORD now, so it is not reset again."))
        if not repaired and "password" not in fields:
            say("The admin account already exists and has full access (password left unchanged).")

    def _report(self, user, email, password):
        """Secret-free facts for the deploy log: the account's state and whether the password signs in."""
        user.refresh_from_db()
        works = bool(password) and authenticate(username=email, password=password) is not None
        name, domain = email.split("@", 1) if "@" in email else (email, "")
        say = self.stdout.write
        say(f"Admin email: {name[:2]}***@{domain}")
        say(f"Account: active={user.is_active} staff={user.is_staff} super_admin={user.is_superuser} "
            f"role={'Super Admin' if user.groups.filter(name=SUPER_ADMIN).exists() else 'none'}")
        if works:
            say(self.style.SUCCESS("Sign-in with PREVIEW_ADMIN_EMAIL and PREVIEW_ADMIN_PASSWORD: WORKS"))
        else:
            say(self.style.ERROR("Sign-in with PREVIEW_ADMIN_EMAIL and PREVIEW_ADMIN_PASSWORD: does NOT work "
                                 "(set PREVIEW_ADMIN_RESET_PASSWORD=true to use the Render password)"))
