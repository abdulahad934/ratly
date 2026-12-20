"""Sign in with Google (OpenID Connect).

How it is kept safe:
- Authorization-code flow with PKCE (S256). Authlib checks the OAuth "state" (stored in this browser's session)
  and the ID token: Google's signature, issuer, audience (our client ID), expiry and the one-time nonce.
- Only the "openid email profile" scopes: name, email address and profile picture. No Gmail or other data.
- Only Google accounts whose email Google has verified are accepted.
- Customers: a Google account is matched on Google's permanent account ID ("sub"). A new email creates a new
  customer account (never staff). An email that already has a password account is NOT taken over: the person
  signs in with the password once and connects Google from "My details".
- Staff: Google sign-in works only after a Super Admin has approved it for that staff member (AdminGoogleAccess).
  Two-step sign-in still applies. Nobody becomes staff by signing in with Google.
- Every refusal is written to the sign-in log.
- One Tap (Google's small account chooser) shows on Log In and Sign Up only in a browser where the customer already
  used Google here, and not again after Logout until the browser is closed. Its ID token gets the same checks
  (signature, issuer, audience, expiry, one-time nonce) and the same account rules. Nobody is signed in without a tap.
"""
import io
import logging
import secrets
import time
from urllib.parse import urlencode, urlparse

import requests
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.ratelimit import client_ip, ratelimit

from .models import CustomerProfile, GoogleAccount, User

log = logging.getLogger("apps.accounts.google")

METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"
SCOPES = "openid email profile"
BACKEND = "django.contrib.auth.backends.ModelBackend"
MODES = ("customer", "admin", "connect")
_clients = {}


def configured():
    conf = getattr(settings, "GOOGLE_OAUTH", {}) or {}
    return bool(conf.get("client_id") and conf.get("client_secret"))


def client():
    """One Authlib client per process (it caches Google's metadata and signing keys)."""
    conf = settings.GOOGLE_OAUTH
    key = (conf["client_id"], conf["client_secret"])
    if key not in _clients:
        _clients.clear()
        _clients[key] = OAuth().register(
            "google", client_id=conf["client_id"], client_secret=conf["client_secret"],
            server_metadata_url=METADATA_URL,
            client_kwargs={"scope": SCOPES, "code_challenge_method": "S256", "default_timeout": 10})
    return _clients[key]


def _claims():
    """What every ID token must say: from Google, and issued for this shop. Authlib does not check the audience
    unless it is asked to, and a token that another website received must never sign anyone in here."""
    return {"iss": {"essential": True, "values": ["https://accounts.google.com", "accounts.google.com"]},
            "aud": {"essential": True, "value": settings.GOOGLE_OAUTH["client_id"]}}


def _failure_page(mode, target="", **query):
    """Where a refused or cancelled attempt goes. Customers keep their return address (for example the cart)."""
    if mode == "admin":
        return reverse("dashboard:login")
    if mode == "connect":
        return reverse("accounts:profile")
    query = {**query, **({"next": target} if target else {})}
    return reverse("accounts:login") + (f"?{urlencode(query)}" if query else "")


def _safe_next(request, target, mode):
    ok = target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
    if mode == "admin":
        return target if ok and target.startswith("/dashboard/") else reverse("dashboard:overview")
    return target if ok else ""


def _record(request, user, email, success, detail):
    from apps.dashboard.models import LoginEvent
    if not success:
        request.sign_in_problem = detail.partition(": ")[2]  # popup.py turns this into a message
    LoginEvent.objects.create(user=user, email=email[:254], success=success, detail=detail[:60],
                              ip=client_ip(request) or None, user_agent=request.META.get("HTTP_USER_AGENT", "")[:200])


def _refuse(request, mode, message, user=None, email="", detail="Google: refused", target=""):
    _record(request, user, email, False, detail)
    messages.error(request, message)
    return redirect(_failure_page(mode, target))


@require_POST
@ratelimit("google-start", 20, 600)
def start(request):
    """The Google button posts here (with the CSRF token); we send the browser to Google's account chooser."""
    mode = request.POST.get("mode", "customer")
    mode = mode if mode in MODES else "customer"
    target = _safe_next(request, request.POST.get("next", ""), mode)
    if not configured():
        messages.error(request, "Google sign-in is not set up yet. Please use your email and password.")
        return redirect(_failure_page(mode, target))
    if mode == "connect" and not request.user.is_authenticated:
        return redirect("accounts:login")
    request.session["google_flow"] = {"mode": mode, "next": target}
    redirect_uri = request.build_absolute_uri(reverse("accounts:google_callback"))
    try:
        return client().authorize_redirect(request, redirect_uri, prompt="select_account")
    except requests.RequestException:
        log.warning("Google sign-in: could not load Google's settings", exc_info=True)
        messages.error(request, "Google could not be reached. Please try again in a moment.")
        return redirect(_failure_page(mode, target))


@ratelimit("google-callback", 20, 600)
def callback(request):
    """Google sends the browser back here with a one-time code; Authlib swaps it for a verified ID token."""
    flow = request.session.pop("google_flow", None)
    if flow is None and "google_done" in request.session and request.user.is_authenticated:
        return redirect(request.session["google_done"])  # the same callback loaded again after it already worked
    flow = flow or {"mode": "customer", "next": ""}
    mode = flow.get("mode") if flow.get("mode") in MODES else "customer"
    target = flow.get("next", "")
    if not configured():
        return redirect(_failure_page(mode, target))
    if request.GET.get("error"):
        # The person pressed "Cancel" on Google's page, or Google refused the request.
        messages.info(request, "Google sign-in was cancelled." if request.GET["error"] == "access_denied"
                      else "Google did not complete the sign-in. Please try again.")
        return redirect(_failure_page(mode, target))
    try:
        token = client().authorize_access_token(request, claims_options=_claims())
    except OAuthError as exc:
        # Includes a wrong or missing state (a forged or replayed link) and an invalid ID token.
        log.warning("Google sign-in refused: %s", exc.error)
        return _refuse(request, mode, "Google sign-in could not be completed. Please try again.",
                       detail="Google: invalid response", target=target)
    except requests.RequestException:
        log.warning("Google sign-in: Google could not be reached", exc_info=True)
        messages.error(request, "Google could not be reached. Please try again in a moment.")
        return redirect(_failure_page(mode, target))
    except Exception as exc:  # e.g. a bad ID token signature, wrong audience or nonce (raised by the JOSE library)
        log.warning("Google sign-in refused: %s", exc.__class__.__name__)
        return _refuse(request, mode, "Google sign-in could not be completed. Please try again.",
                       detail="Google: invalid token", target=target)
    return _finish(request, mode, token.get("userinfo") or {}, target)


def _finish(request, mode, info, target):
    """Google has proved who this is (info comes from a verified ID token): find or create the shop account."""
    sub, email = str(info.get("sub") or ""), str(info.get("email") or "").strip().lower()
    if not sub or not email:
        return _refuse(request, mode, "Google did not share an email address, so we cannot sign you in.",
                       detail="Google: no email", target=target)
    if info.get("email_verified") is not True:
        return _refuse(request, mode, "This Google account's email address is not verified by Google.",
                       email=email, detail="Google: email not verified", target=target)

    if mode == "connect":
        return _connect(request, sub, email, info)

    link = GoogleAccount.objects.select_related("user").filter(sub=sub).first()
    user = link.user if link else User.objects.filter(email__iexact=email).first()
    if user is not None and not user.is_active:
        return _refuse(request, mode, "This account is blocked. Please contact the shop.", user, email,
                       "Google: blocked account", target)
    if user is not None and user.is_staff:
        if mode != "admin":
            # Customer sign-in never opens a staff account: staff use the staff sign-in page.
            return _refuse(request, mode, "Staff accounts cannot use customer Google sign-in. Please use Staff "
                                          "sign in.", user, email, "Google: staff on customer page", target)
        return _staff_sign_in(request, mode, user, link, sub, email, info, target)
    if mode == "admin":
        what = "is a customer account" if user else "is not a staff account"
        return _refuse(request, mode, f"This Google account ({email}) {what}, so it cannot open the admin panel. "
                       "Ask the shop owner to approve it.", user, email, "Google: not staff")
    if user is None:
        user = _create_customer(sub, email, info)
        if user is None:
            messages.error(request, "Your account could not be created. Please try again.")
            return redirect(_failure_page(mode, target))
        messages.success(request, "Welcome. Your account is ready.")
    elif link is None:
        # An existing email/password account: we never link it silently (someone may have registered that email
        # before its real owner). The owner signs in with the password once, then connects Google.
        _record(request, user, email, False, "Google: account exists")
        messages.error(request, f"An account for {email} already exists. Sign in with your password, then use "
                                "\"Connect Google\" under My details to use Google next time.")
        return redirect(_failure_page(mode, target, email=email))
    _touch(user, sub, email, info)
    target = target or reverse("accounts:dashboard")
    response = _sign_in(request, user, target)
    request.session["google_done"] = target
    response.set_cookie(RETURNING, "1", max_age=180 * 24 * 3600, httponly=True, samesite="Lax",
                        secure=settings.SESSION_COOKIE_SECURE)
    response.delete_cookie(PAUSED)
    return response


# ---------- One Tap ----------

RETURNING, PAUSED = "g_returning", "g_paused"  # cookies: used Google here before; logged out in this browser session


def one_tap(request):
    """What the Log In and Sign Up templates need to show Google's account chooser, or None when it should not show."""
    if (not configured() or request.user.is_authenticated or not request.COOKIES.get(RETURNING)
            or request.COOKIES.get(PAUSED)):
        return None
    request.allow_google_script = True  # lets this page's security headers admit Google's script
    nonce = request.session.setdefault("google_tap_nonce", secrets.token_urlsafe(24))
    return {"client_id": settings.GOOGLE_OAUTH["client_id"], "nonce": nonce}


@require_POST
@ratelimit("google-one-tap", 20, 600)
def one_tap_sign_in(request):
    """One Tap's ID token arrives from our own page (with the CSRF token) and is verified here, on the server."""
    target = _safe_next(request, request.POST.get("next", ""), "customer")
    nonce = request.session.pop("google_tap_nonce", "")  # works once
    if request.user.is_authenticated:
        return redirect(target or "accounts:dashboard")  # already signed in by the first of two requests
    if not configured():
        return redirect(_failure_page("customer", target))
    try:
        if not nonce:
            raise ValueError("no nonce")
        info = client().parse_id_token({"id_token": request.POST.get("credential", "")[:8000]}, nonce,
                                       claims_options=_claims())
    except requests.RequestException:
        log.warning("Google One Tap: Google could not be reached", exc_info=True)
        messages.error(request, "Google could not be reached. Please try again in a moment.")
        return redirect(_failure_page("customer", target))
    except Exception as exc:  # a forged, expired or replayed token
        log.warning("Google One Tap refused: %s", exc.__class__.__name__)
        return _refuse(request, "customer", "Google sign-in could not be completed. Please try again.",
                       detail="Google: invalid token", target=target)
    return _finish(request, "customer", info, target)


def _staff_sign_in(request, mode, user, link, sub, email, info, target):
    from apps.dashboard.models import AdminGoogleAccess
    access = AdminGoogleAccess.objects.filter(user=user).first()
    if access is None:
        return _refuse(request, mode, "Google sign-in has not been approved for this staff account. Sign in with "
                                      "your password, or ask a Super Admin to approve Google sign-in for you.",
                       user, email, "Google: not approved")
    if link is None and user.email.lower() != email:
        return _refuse(request, mode, "This Google account does not match the staff account's email.",
                       user, email, "Google: email mismatch")
    if link is None and GoogleAccount.objects.filter(user=user).exists():
        return _refuse(request, mode, "A different Google account is linked to this staff account.",
                       user, email, "Google: other account linked")
    access.last_used_at = timezone.now()
    access.save(update_fields=["last_used_at"])
    _touch(user, sub, email, info)
    if not target.startswith("/dashboard/"):
        target = reverse("dashboard:overview")
    return _sign_in(request, user, target)


def _sign_in(request, user, target):
    from apps.dashboard import twofactor
    request.login_method = "Google"  # shown in the sign-in log
    if user.is_staff and twofactor.is_enabled(user):
        request.session["pending_2fa"] = {"user": user.pk, "backend": BACKEND, "next": target, "method": "Google",
                                          "until": int(time.time()) + 300, "tries": 0}
        return redirect("accounts:login_verify")
    login(request, user, backend=BACKEND)
    return redirect(target)


def _create_customer(sub, email, info):
    try:
        with transaction.atomic():
            user = User.objects.create_user(email, None, first_name=str(info.get("given_name", ""))[:150],
                                            last_name=str(info.get("family_name", ""))[:150])  # no password
            CustomerProfile.objects.create(user=user)
            GoogleAccount.objects.create(user=user, sub=sub, email=email, picture=_picture_url(info))
    except IntegrityError:  # the same person pressed the button twice at once: use the account just made
        link = GoogleAccount.objects.select_related("user").filter(sub=sub).first()
        return link.user if link else None
    save_avatar(user, _picture_url(info))
    return user


def _touch(user, sub, email, info):
    """Link (if new) and remember the latest Google email and picture."""
    picture = _picture_url(info)
    GoogleAccount.objects.update_or_create(user=user, defaults={"sub": sub, "email": email, "picture": picture,
                                                                "last_login_at": timezone.now()})
    if not user.first_name and info.get("given_name"):
        user.first_name, user.last_name = str(info["given_name"])[:150], str(info.get("family_name", ""))[:150]
        user.save(update_fields=["first_name", "last_name"])
    save_avatar(user, picture)


def _connect(request, sub, email, info):
    user = request.user
    if not user.is_authenticated:
        return redirect("accounts:login")
    other = GoogleAccount.objects.filter(sub=sub).exclude(user=user).first()
    if other:
        messages.error(request, "That Google account is already connected to a different account.")
        return redirect("accounts:profile")
    if GoogleAccount.objects.filter(user=user).exclude(sub=sub).exists():
        messages.error(request, "Another Google account is already connected. Disconnect it first.")
        return redirect("accounts:profile")
    _touch(user, sub, email, info)
    messages.success(request, f"Google account {email} connected. You can now use \"Continue with Google\".")
    return redirect("accounts:profile")


@require_POST
@login_required
def disconnect(request):
    from .social import other_sign_in_methods
    user = request.user
    if not other_sign_in_methods(user, "google"):
        messages.error(request, "Set a password first, otherwise you could not sign in any more.")
        return redirect("accounts:password")
    GoogleAccount.objects.filter(user=user).delete()
    messages.success(request, "Google account disconnected.")
    response = redirect("accounts:profile")
    response.delete_cookie(RETURNING)  # consent withdrawn: no One Tap in this browser any more
    return response


def _picture_url(info):
    url = str(info.get("picture") or "")
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    ok = parts.scheme == "https" and (host == "googleusercontent.com" or host.endswith(".googleusercontent.com"))
    return url[:500] if ok else ""


def save_avatar(user, url, max_bytes=2_000_000):
    """Copy the Google profile picture (only from Google's picture servers) into our media folder, once.
    Any problem is ignored: a missing picture never blocks a sign-in."""
    if not url:
        return
    profile, _ = CustomerProfile.objects.get_or_create(user=user)
    if profile.avatar:
        return
    try:
        from PIL import Image
        response = requests.get(url, timeout=5, stream=True, allow_redirects=False)
        response.raise_for_status()
        data = b""
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) > max_bytes:
                return
        with Image.open(io.BytesIO(data)) as probe:
            if probe.width * probe.height > 4096 * 4096:
                return
            probe.verify()
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert("RGB")
            image.thumbnail((256, 256))
            out = io.BytesIO()
            image.save(out, "JPEG", quality=85)
        profile.avatar.save(f"{user.pk}-{secrets.token_hex(4)}.jpg", ContentFile(out.getvalue()), save=True)
    except Exception:
        log.info("Google profile picture not saved for user %s", user.pk, exc_info=True)
