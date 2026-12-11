"""Email confirmation for customer accounts.

- When it is on (settings.EMAIL_VERIFICATION, "auto" = when real email is set up), a new registration must click the
  emailed link before the first sign-in. Accounts that existed before keep working; they can confirm any time.
- Links are signed, one-time (the token changes once the email is confirmed) and expire after
  PASSWORD_RESET_TIMEOUT (three days by default). Links use SITE_URL, never the request's Host header.
- A confirmed email is what lets Google or LinkedIn sign-in join an existing password account safely.
"""
import logging

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.core.site import site

from .models import CustomerProfile

log = logging.getLogger("apps.accounts.verification")


class EmailTokenGenerator(PasswordResetTokenGenerator):
    key_salt = "apps.accounts.verification.EmailTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        profile = CustomerProfile.objects.filter(user=user).first()
        confirmed = profile.email_verified_at.isoformat() if profile and profile.email_verified_at else ""
        return f"{user.pk}{user.email}{confirmed}{user.is_active}{timestamp}"


tokens = EmailTokenGenerator()


def required():
    mode = getattr(settings, "EMAIL_VERIFICATION", "auto")
    if mode in ("required", "on", "true"):
        return True
    if mode in ("off", "false"):
        return False
    return "smtp" in settings.EMAIL_BACKEND


def is_verified(user):
    profile = CustomerProfile.objects.filter(user=user).only("email_verified_at").first()
    return bool(profile and profile.email_verified_at)


def must_confirm(user):
    """True when this account may not sign in yet: registered with confirmation on and not confirmed."""
    profile = CustomerProfile.objects.filter(user=user).only("verification_required", "email_verified_at").first()
    return bool(profile and profile.verification_required and not profile.email_verified_at)


def mark_verified(user):
    CustomerProfile.objects.update_or_create(user=user, defaults={"email_verified_at": timezone.now(),
                                                                  "verification_required": False})


def _send(user, subject, template, extra=None):
    context = {"user": user, "BRAND": site()["BRAND"], "SITE_URL": settings.SITE_URL, **(extra or {})}
    try:
        send_mail(subject, render_to_string(template, context), None, [user.email])
    except Exception:  # noqa: BLE001 - a mail problem must not break registration; it is logged for the owner
        log.exception("Could not send %s to user %s", template, user.pk)


def send_link(user):
    path = reverse("accounts:verify_email", args=[urlsafe_base64_encode(force_bytes(user.pk)), tokens.make_token(user)])
    _send(user, f"Confirm your email for {site()['BRAND']['name']}", "emails/verify_email.txt",
          {"link": settings.SITE_URL + path})


def send_already_registered(user):
    """Someone tried to register an email that already has an account: tell its owner, not the visitor."""
    _send(user, f"Your {site()['BRAND']['name']} account", "emails/already_registered.txt",
          {"login": settings.SITE_URL + reverse("accounts:login"),
           "reset": settings.SITE_URL + reverse("accounts:password_reset")})


def may_join(user, provider_verified):
    """May a social sign-in whose email matches this existing account be joined to it automatically?
    Only if the provider verified the email (True, not unknown) and the shop account cannot have been registered by
    someone else: its email is confirmed, or it has no password at all. Never for staff or blocked accounts."""
    return (provider_verified is True and user.is_active and not user.is_staff
            and (is_verified(user) or not user.has_usable_password()))
