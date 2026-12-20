"""Sign up and log in with a mobile number and an SMS code (the popup in templates/includes/auth_popup.html).

How it is kept safe:
- The 6-digit code is made here, sent only by SMS, and stored only as a keyed hash. It works for 5 minutes, once, for
  at most 5 tries, and only in the browser that asked for it. Asking for a new code cancels the previous one.
- Sending is limited: one code a minute, 5 an hour and 10 a day for a number; 15 an hour for an address on the
  internet; and SMS_CODE_DAILY_LIMIT a day for the whole shop, so nobody can run up the SMS bill.
- Accounts are matched on PhoneAccount, the number the customer proved to own. The contact number typed into a profile
  or an order proves nothing and is never used to open an account. Staff accounts are refused.
- Whether a number has an account is only told to the person who has just proved to own that number.
Every answer is JSON with a message for the popup.
"""
import hmac
import logging
import secrets
import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.core.ratelimit import client_ip, hit
from apps.marketing import sms

from .models import BENGALI_DIGITS, CustomerProfile, PhoneAccount, PhoneCode, User, normalise_phone

log = logging.getLogger("apps.accounts.phone")
BACKEND = "django.contrib.auth.backends.ModelBackend"
CODE_MINUTES, TRIES, RESEND_SECONDS, PER_HOUR, PER_DAY, PER_IP_HOUR = 5, 5, 60, 5, 10, 15
PROVEN_SECONDS = 600  # after a correct code for a number without an account: time to accept the terms and sign up

BAD_PHONE = "Enter a valid mobile number, for example 1712345678."
NOT_READY = "SMS codes are not available right now. Please use your email and password."
TOO_MANY = "Too many attempts. Please try again later."
NEED_CONSENT = "Please accept the Terms of Use and Privacy Policy to continue."
CODE_GONE = "This code has expired. Please request a new one."


def ready():
    return sms.is_configured()


def fail(message, status=400, **extra):
    return JsonResponse({"ok": False, "message": message, **extra}, status=status)


def read_phone(value):
    """01XXXXXXXXX from what was typed after the fixed +880: with or without the 0, in Bengali or English digits."""
    digits = "".join(c for c in str(value or "")[:30].translate(BENGALI_DIGITS) if c not in " -()\u00a0")
    if digits[:1] == "1":
        digits = "0" + digits
    return normalise_phone(digits)


def code_hash(phone, code):
    return salted_hmac("apps.accounts.phone", f"{phone}:{code}", algorithm="sha256").hexdigest()


def success_url(request):
    target = request.POST.get("next", "")
    safe = url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
    return target if safe else reverse("accounts:dashboard")


def send_problem(phone, ip):
    """Why no code may be sent now, as (message, seconds to wait), or None."""
    now = timezone.now()
    sent = PhoneCode.objects.filter(created_at__gt=now - timedelta(days=1))
    mine = sent.filter(phone=phone)
    last = mine.order_by("-created_at").first()
    if last and (wait := RESEND_SECONDS - int((now - last.created_at).total_seconds())) > 0:
        return f"Please wait {wait} second{'' if wait == 1 else 's'} before requesting a new code.", wait
    hour = now - timedelta(hours=1)
    if (mine.filter(created_at__gt=hour).count() >= PER_HOUR or mine.count() >= PER_DAY
            or sent.filter(ip=ip or None, created_at__gt=hour).count() >= PER_IP_HOUR):
        return TOO_MANY, 0
    if sent.count() >= settings.SMS["code_daily_limit"]:
        log.error("SMS code daily limit reached; no more codes today")
        return NOT_READY, 0
    return None


@require_POST
def send(request):
    """Step 1: send a code to the number."""
    purpose = "signup" if request.POST.get("purpose") == "signup" else "login"
    if request.user.is_authenticated:
        return JsonResponse({"ok": True, "redirect": success_url(request)})
    try:
        phone = read_phone(request.POST.get("phone"))
    except ValidationError:
        return fail(BAD_PHONE, field="phone")
    consent = request.POST.get("consent") == "on"
    if purpose == "signup" and not consent:
        return fail(NEED_CONSENT, field="consent")
    proven = request.session.get("phone_proven") or {}
    if purpose == "signup" and proven.get("phone") == phone and proven.get("until", 0) > time.time():
        return sign_up(request, phone)  # proved a moment ago on the Log In form: no second SMS
    if not ready():
        return fail(NOT_READY, 503)
    ip, code = client_ip(request), f"{secrets.randbelow(10 ** 6):06d}"
    with transaction.atomic():
        PhoneCode.objects.filter(created_at__lt=timezone.now() - timedelta(days=2)).delete()
        if problem := send_problem(phone, ip):
            return fail(problem[0], 429, wait=problem[1])
        PhoneCode.objects.filter(phone=phone, used_at=None).update(used_at=timezone.now())
        row = PhoneCode.objects.create(phone=phone, purpose=purpose, code_hash=code_hash(phone, code), ip=ip or None,
                                       consent=consent and purpose == "signup",
                                       expires_at=timezone.now() + timedelta(minutes=CODE_MINUTES))
    ok, _ = sms.deliver(phone, f"Your verification code is {code}.")
    if not ok:
        PhoneCode.objects.filter(pk=row.pk).update(used_at=timezone.now())  # still counted, never usable
        return fail("The SMS could not be sent. Please try again in a moment.", 502)
    request.session["phone_code"] = row.pk
    return JsonResponse({"ok": True, "wait": RESEND_SECONDS, "phone": f"+880 {phone[1:5]}-{phone[5:]}"})


@require_POST
def verify(request):
    """Step 2: check the code, then open the account (or create it on the sign-up form)."""
    if request.user.is_authenticated:
        return JsonResponse({"ok": True, "redirect": success_url(request)})
    if hit(f"phone-verify:{client_ip(request)}", 60, 3600):
        return fail(TOO_MANY, 429)
    code = "".join(c for c in request.POST.get("code", "")[:20].translate(BENGALI_DIGITS) if c not in " -")
    if not (len(code) == 6 and code.isascii() and code.isdigit()):
        return fail("Enter the 6-digit code.", field="code")
    row = PhoneCode.objects.filter(pk=request.session.get("phone_code"))
    live = row.filter(used_at=None, expires_at__gt=timezone.now())
    # The try is counted before the code is compared, so many requests at once cannot get extra tries.
    if not live.filter(tries__lt=TRIES).update(tries=F("tries") + 1):
        return fail("Too many wrong codes. Please request a new one." if live.exists() else CODE_GONE, field="code", resend=True)
    found = row.get()
    if not hmac.compare_digest(found.code_hash, code_hash(found.phone, code)):
        left = TRIES - found.tries
        if left < 1:
            return fail("Too many wrong codes. Please request a new one.", field="code", resend=True)
        return fail(f"That code is not correct. You have {left} {'try' if left == 1 else 'tries'} left.", field="code")
    if not live.update(used_at=timezone.now()):
        return fail(CODE_GONE, field="code", resend=True)  # the same code sent twice at once
    request.session.pop("phone_code", None)
    account = PhoneAccount.objects.select_related("user").filter(phone=found.phone).first()
    if account:
        return open_account(request, account.user)
    if found.purpose == "signup" and found.consent:
        return sign_up(request, found.phone)
    request.session["phone_proven"] = {"phone": found.phone, "until": int(time.time()) + PROVEN_SECONDS}
    return JsonResponse({"ok": True, "signup": True, "message": (
        "Your number is verified, but it has no account yet. Accept the terms to create one.")})


def sign_up(request, phone):
    """The number is proven and the terms were accepted."""
    try:
        with transaction.atomic():
            user = User(email="")
            user.set_unusable_password()
            user.save()
            CustomerProfile.objects.create(user=user, phone=phone)
            PhoneAccount.objects.create(user=user, phone=phone, terms_accepted_at=timezone.now())
    except IntegrityError:  # an account with this number was made a moment ago
        user = PhoneAccount.objects.select_related("user").get(phone=phone).user
    return open_account(request, user)


def open_account(request, user):
    from apps.dashboard.models import LoginEvent

    if user.is_staff or not user.is_active:
        LoginEvent.objects.create(user=user, email=user.email, success=False, detail="SMS code: refused",
                                  ip=client_ip(request) or None,
                                  user_agent=request.META.get("HTTP_USER_AGENT", "")[:200])
        return fail("This account cannot log in here. Please contact the shop.", 403)
    request.session.pop("phone_proven", None)
    request.login_method = "SMS code"  # shown in the sign-in log
    login(request, user, backend=BACKEND)  # this also moves the guest cart into the account, once
    return JsonResponse({"ok": True, "redirect": success_url(request)})


@require_GET
@never_cache
def session(request):
    """The popup asks this when it opens: a page from before signing in (Back, another tab) may be out of date."""
    return JsonResponse({"signed_in": request.user.is_authenticated})
