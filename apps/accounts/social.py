"""Sign in with Facebook or LinkedIn (OAuth 2.0 authorization-code flow). Google lives in google.py.

How it is kept safe (the same rules as Google):
- A random one-time "state" is kept in this browser's session and must come back unchanged within 10 minutes, so a
  forged or replayed callback link is refused. The code is swapped for a token server-to-server with our secret.
- Only basic profile scopes: Facebook "email,public_profile"; LinkedIn "openid profile email". Nothing is posted.
- Accounts are matched on the provider's permanent user ID. A new email creates a customer account (never staff).
- An email that already has an account is joined automatically only when both sides have proved the email: the
  provider says it is verified (LinkedIn does; Facebook gives no such flag, so never automatically) AND the shop
  account's email is confirmed (or it has no password). Otherwise nothing is linked: the person signs in the usual
  way once, then connects under "My details". So an unconfirmed registration can never capture someone's login.
- Staff accounts cannot use Facebook or LinkedIn; they sign in with their password (or approved Google).
- Secrets come from environment variables only. Every refusal is written to the sign-in log.
"""
import hashlib
import hmac
import logging
import secrets
import time
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.ratelimit import client_ip, ratelimit

from .models import CustomerProfile, GoogleAccount, SocialAccount, User

log = logging.getLogger("apps.accounts.social")
BACKEND = "django.contrib.auth.backends.ModelBackend"
TIMEOUT = 10
STATE_MAX_AGE = 600


class ProviderError(Exception):
    """The provider answered, but not with what we need. The message is safe to show."""


def _facebook_conf():
    return getattr(settings, "FACEBOOK_OAUTH", {}) or {}


def _linkedin_conf():
    return getattr(settings, "LINKEDIN_OAUTH", {}) or {}


def _graph(path=""):
    return f"https://graph.facebook.com/{_facebook_conf().get('version') or 'v21.0'}{path}"


def _facebook_profile(token):
    proof = hmac.new(credentials("facebook")[1].encode(), token.encode(), hashlib.sha256).hexdigest()
    response = requests.get(_graph("/me"), timeout=TIMEOUT, params={
        "fields": "id,first_name,last_name,email", "access_token": token, "appsecret_proof": proof})
    response.raise_for_status()
    data = response.json()
    # Facebook does not say whether the email is verified: None = unknown (fine for a new account, never enough to
    # join an existing one).
    return {"uid": str(data.get("id") or ""), "email": str(data.get("email") or ""), "email_verified": None,
            "first_name": str(data.get("first_name") or ""), "last_name": str(data.get("last_name") or "")}


def _linkedin_profile(token):
    response = requests.get("https://api.linkedin.com/v2/userinfo", timeout=TIMEOUT,
                            headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    data = response.json()
    return {"uid": str(data.get("sub") or ""), "email": str(data.get("email") or ""),
            "email_verified": data.get("email_verified") is True,
            "first_name": str(data.get("given_name") or ""), "last_name": str(data.get("family_name") or "")}


PROVIDERS = {
    "facebook": {
        "label": "Facebook", "conf": _facebook_conf, "scope": "email,public_profile",
        "authorize": lambda: f"https://www.facebook.com/{_facebook_conf().get('version') or 'v21.0'}/dialog/oauth",
        "token": lambda: _graph("/oauth/access_token"), "profile": _facebook_profile,
    },
    "linkedin": {
        "label": "LinkedIn", "conf": _linkedin_conf, "scope": "openid profile email",
        "authorize": lambda: "https://www.linkedin.com/oauth/v2/authorization",
        "token": lambda: "https://www.linkedin.com/oauth/v2/accessToken", "profile": _linkedin_profile,
    },
}
MODES = ("customer", "connect")


def credentials(provider):
    conf = PROVIDERS[provider]["conf"]() if provider in PROVIDERS else {}
    clean = lambda value: str(value or "").strip().strip("'\"").strip()  # noqa: E731
    return clean(conf.get("client_id")), clean(conf.get("client_secret"))


def problem(provider):
    """Why this provider's button is hidden ("" when ready). Never includes a secret."""
    client_id, secret = credentials(provider)
    names = {"facebook": ("FACEBOOK_APP_ID", "FACEBOOK_APP_SECRET"),
             "linkedin": ("LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET")}[provider]
    if not client_id and not secret:
        return f"{names[0]} and {names[1]} are not set."
    if not client_id or not secret:
        return f"{names[0] if not client_id else names[1]} is empty."
    if provider == "facebook" and not client_id.isdigit():
        return "FACEBOOK_APP_ID must be the numeric App ID from App settings > Basic."
    if secret == client_id:
        return f"{names[1]} holds the ID. Paste the secret instead."
    return ""


def configured(provider):
    return provider in PROVIDERS and not problem(provider)


def _provider(code):
    if code not in PROVIDERS:
        raise Http404
    return PROVIDERS[code]


def _redirect_uri(request, code):
    return request.build_absolute_uri(reverse("accounts:social_callback", args=[code]))


def _failure_page(mode):
    return "accounts:profile" if mode == "connect" else "accounts:login"


def _record(request, user, email, success, detail):
    from apps.dashboard.models import LoginEvent
    LoginEvent.objects.create(user=user, email=email[:254], success=success, detail=detail[:60],
                              ip=client_ip(request) or None, user_agent=request.META.get("HTTP_USER_AGENT", "")[:200])


def _refuse(request, mode, message, user=None, email="", detail="refused"):
    _record(request, user, email, False, detail)
    messages.error(request, message)
    return redirect(_failure_page(mode))


@require_POST
@ratelimit("social-start", 20, 600)
def start(request, provider):
    """The button posts here (with the CSRF token); we send the browser to the provider's sign-in page."""
    info = _provider(provider)
    mode = request.POST.get("mode") if request.POST.get("mode") in MODES else "customer"
    if not configured(provider):
        messages.error(request, f"{info['label']} sign-in is not set up yet. Please use your email and password.")
        return redirect(_failure_page(mode))
    if mode == "connect" and not request.user.is_authenticated:
        return redirect("accounts:login")
    target = request.POST.get("next", "")
    safe = target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
    state = secrets.token_urlsafe(32)
    request.session["social_flow"] = {"provider": provider, "state": state, "mode": mode,
                                      "next": target if safe else "", "at": int(time.time())}
    query = {"response_type": "code", "client_id": credentials(provider)[0], "state": state,
             "redirect_uri": _redirect_uri(request, provider), "scope": info["scope"]}
    return redirect(f"{info['authorize']()}?{urlencode(query)}")


@ratelimit("social-callback", 20, 600)
def callback(request, provider):
    """The provider sends the browser back here with a one-time code (or an error)."""
    info = _provider(provider)
    label = info["label"]
    flow = request.session.pop("social_flow", None) or {}
    mode = flow.get("mode") if flow.get("mode") in MODES else "customer"
    if not configured(provider):
        return redirect(_failure_page(mode))
    if request.GET.get("error"):
        # The person pressed "Cancel", or the provider refused the request.
        cancelled = request.GET["error"] in ("access_denied", "user_cancelled_login", "user_cancelled_authorize")
        messages.info(request, f"{label} sign-in was cancelled." if cancelled
                      else f"{label} did not complete the sign-in. Please try again.")
        return redirect(_failure_page(mode))
    state = request.GET.get("state", "")
    if (flow.get("provider") != provider or not state or not hmac.compare_digest(state, str(flow.get("state", "")))
            or time.time() - flow.get("at", 0) > STATE_MAX_AGE):
        return _refuse(request, mode, f"{label} sign-in expired or was not started here. Please try again.",
                       detail=f"{label}: bad state")
    code = request.GET.get("code", "")
    if not code:
        return _refuse(request, mode, f"{label} sign-in could not be completed. Please try again.",
                       detail=f"{label}: no code")
    try:
        profile = info["profile"](_exchange(request, provider, info, code))
    except ProviderError as exc:
        return _refuse(request, mode, str(exc), detail=f"{label}: invalid response")
    except (requests.RequestException, ValueError):
        log.warning("%s sign-in: provider could not be reached or answered badly", label, exc_info=True)
        messages.error(request, f"{label} could not be reached. Please try again in a moment.")
        return redirect(_failure_page(mode))

    uid, email = profile["uid"], profile["email"].strip().lower()
    if not uid:
        return _refuse(request, mode, f"{label} sign-in could not be completed. Please try again.",
                       detail=f"{label}: no account ID")
    if mode == "connect":
        return _connect(request, provider, label, uid, email)
    if not email:
        return _refuse(request, mode, f"Your {label} account did not share an email address, so we cannot sign you "
                                      "in with it. Please create an account with your email instead.",
                       detail=f"{label}: no email")
    if profile["email_verified"] is False:
        return _refuse(request, mode, f"This {label} account's email address is not verified by {label}.",
                       email=email, detail=f"{label}: email not verified")

    link = SocialAccount.objects.select_related("user").filter(provider=provider, uid=uid).first()
    user = link.user if link else User.objects.filter(email__iexact=email).first()
    if user is not None and not user.is_active:
        return _refuse(request, mode, "This account is blocked. Please contact the shop.", user, email,
                       f"{label}: blocked account")
    if user is not None and user.is_staff:
        return _refuse(request, mode, f"Staff accounts cannot sign in with {label}. Please use your password.",
                       user, email, f"{label}: staff account")
    if user is None:
        user = _create_customer(provider, uid, email, profile)
        if user is None:
            messages.error(request, "Your account could not be created. Please try again.")
            return redirect("accounts:login")
        messages.success(request, "Welcome. Your account is ready.")
    elif link is None:
        from .verification import may_join
        if not may_join(user, profile["email_verified"]):
            # Not proven on both sides: never link silently. The owner signs in once, then connects.
            _record(request, user, email, False, f"{label}: account exists")
            messages.error(request, f"An account for {email} already exists. Sign in with your password (or the way "
                                    f"you signed in before), then use \"Connect {label}\" under My details.")
            return redirect(reverse("accounts:login") + "?" + urlencode({"email": email}))
        try:
            SocialAccount.objects.create(user=user, provider=provider, uid=uid, email=email,
                                         last_login_at=timezone.now())
        except IntegrityError:
            messages.error(request, f"A different {label} account is already connected to {email}.")
            return redirect("accounts:login")
        messages.success(request, f"{label} is now connected to your account.")
    else:
        SocialAccount.objects.filter(pk=link.pk).update(email=email, last_login_at=timezone.now())
    request.login_method = label  # shown in the sign-in log
    login(request, user, backend=BACKEND)
    return redirect(flow.get("next") or reverse("accounts:dashboard"))


def _exchange(request, provider, info, code):
    """Swap the one-time code for an access token, server-to-server, with our client secret."""
    client_id, secret = credentials(provider)
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": _redirect_uri(request, provider),
            "client_id": client_id, "client_secret": secret}
    response = requests.post(info["token"](), data=data, timeout=TIMEOUT, headers={"Accept": "application/json"})
    if response.status_code >= 500:
        response.raise_for_status()
    token = (response.json() or {}).get("access_token") if response.content else None
    if response.status_code != 200 or not token:
        log.warning("%s token exchange refused (HTTP %s)", info["label"], response.status_code)
        raise ProviderError(f"{info['label']} sign-in could not be completed. Please try again.")
    return str(token)


def _create_customer(provider, uid, email, profile):
    try:
        with transaction.atomic():
            user = User.objects.create_user(email, None, first_name=profile["first_name"][:150],
                                            last_name=profile["last_name"][:150])  # no password
            CustomerProfile.objects.create(user=user)
            SocialAccount.objects.create(user=user, provider=provider, uid=uid, email=email,
                                         last_login_at=timezone.now())
    except IntegrityError:  # the same person pressed the button twice at once, or the email was just taken
        return None
    if profile["email_verified"] is True:
        from .verification import mark_verified
        mark_verified(user)
    return user


def _connect(request, provider, label, uid, email):
    user = request.user
    if not user.is_authenticated:
        return redirect("accounts:login")
    if SocialAccount.objects.filter(provider=provider, uid=uid).exclude(user=user).exists():
        messages.error(request, f"That {label} account is already connected to a different account.")
        return redirect("accounts:profile")
    if SocialAccount.objects.filter(provider=provider, user=user).exclude(uid=uid).exists():
        messages.error(request, f"Another {label} account is already connected. Disconnect it first.")
        return redirect("accounts:profile")
    SocialAccount.objects.update_or_create(user=user, provider=provider,
                                           defaults={"uid": uid, "email": email, "last_login_at": timezone.now()})
    messages.success(request, f"{label} connected. You can now use \"Continue with {label}\".")
    return redirect("accounts:profile")


def other_sign_in_methods(user, excluding):
    """How many other ways this person can still sign in, if `excluding` ("google", "facebook", ...) is removed."""
    count = int(user.has_usable_password())
    if excluding != "google":
        count += GoogleAccount.objects.filter(user=user).exists()
    count += SocialAccount.objects.filter(user=user).exclude(provider=excluding).count()
    return count


@require_POST
@login_required
def disconnect(request, provider):
    label = _provider(provider)["label"]
    if not other_sign_in_methods(request.user, provider):
        messages.error(request, "Set a password first, otherwise you could not sign in any more.")
        return redirect("accounts:password")
    SocialAccount.objects.filter(user=request.user, provider=provider).delete()
    messages.success(request, f"{label} disconnected.")
    return redirect("accounts:profile")


def buttons():
    """The social sign-in buttons to show, in order. Only providers whose credentials are set appear."""
    from .google import configured as google_ready
    rows = [("google", "Google", google_ready())] + [(k, v["label"], configured(k)) for k, v in PROVIDERS.items()]
    return [{"code": code, "label": label} for code, label, ready in rows if ready]
