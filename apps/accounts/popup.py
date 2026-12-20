"""Google and Facebook started from the popup: when the attempt is cancelled or refused, the customer returns to the
page they were on, the popup opens again and says why. (Started from the full Log In page, everything stays
as it was.)"""
from functools import wraps
from urllib.parse import parse_qsl, urlencode, urlsplit

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

NOTICES = {
    "cancelled": "{provider} log in was cancelled. You can try again.",
    "account exists": "An account for {email} already exists. Log in with your password, then connect {provider} "
                      "under My details.",
    "blocked account": "This account is blocked. Please contact the shop.",
    "staff": "Staff accounts cannot log in here.",
    "no email": "{provider} did not share your email address, so we could not log you in.",
    "email not verified": "Your {provider} account's email address is not verified.",
    "unavailable": "{provider} log in is not available right now.",
    "failed": "{provider} log in could not be completed. Please try again.",
}
PROVIDERS = {"google": "Google", "facebook": "Facebook"}


def back_address(request):
    """The page the popup was open on (posted by the popup only), or ""."""
    back = request.POST.get("popup_back", "")[:500]
    if not back.startswith("/") or back.startswith("/account/"):
        return ""
    return back if url_has_allowed_host_and_scheme(back, {request.get_host()}, request.is_secure()) else ""


def returns_to_popup(session_key):
    """For a provider's start and callback views. The view stays unchanged: its answer is only redirected."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, provider="google"):
            args = () if session_key == "google" else (provider,)
            if request.method == "POST":
                back = request.session["popup_back"] = back_address(request)
            else:
                back = request.session.get("popup_back", "")
            response = view(request, *args)
            left = response.status_code == 302 and urlsplit(response["Location"]).netloc
            if left:
                return response  # on the way to the provider
            request.session.pop("popup_back", None)
            if not back or request.user.is_authenticated or response.status_code != 302:
                return response
            where = urlsplit(response["Location"])
            if where.path != reverse("accounts:login"):
                return response
            query = dict(parse_qsl(where.query))
            list(messages.get_messages(request))  # the messages meant for the full page
            from .google import configured as google_ready
            from .social import configured
            problem = getattr(request, "sign_in_problem", "failed")
            if not (google_ready() if provider == "google" else configured(provider)):
                problem = "unavailable"
            elif request.GET.get("error", "") in ("access_denied", "user_cancelled_login", "user_cancelled_authorize"):
                problem = "cancelled"
            elif problem.startswith("staff"):
                problem = "staff"
            request.session["popup_notice"] = {
                "text": NOTICES.get(problem, NOTICES["failed"]).format(
                    provider=PROVIDERS.get(provider, provider), email=query.get("email", "")),
                "email": query.get("email", ""), "next": query.get("next", "")}
            return redirect(back)
        return wrapped
    return decorator


def notice(request):
    """Shown once, by the next page."""
    if not hasattr(request, "_popup_notice"):  # a page may render several templates
        request._popup_notice = request.session.pop("popup_notice") if "popup_notice" in request.session else None
    return request._popup_notice
