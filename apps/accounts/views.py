import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash, views as auth_views
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.ratelimit import ratelimit
from apps.core.site import site

from . import google
from .forms import AddressForm, LoginForm, ProfileForm, RegisterForm
from .models import User


@method_decorator(ratelimit("login", 10, 600), name="dispatch")
class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    for_customers = True  # the staff sign-in page (a subclass) turns this off

    def get(self, request, *args, **kwargs):
        # A signed-in customer has nothing to do here: straight on to the cart, or wherever they were going.
        if self.for_customers and request.user.is_authenticated and not request.user.is_staff:
            return redirect(self.get_success_url())
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "messages_inline": True,  # shown inside the sign-in card
                "one_tap": google.one_tap(self.request) if self.for_customers else None}

    def form_invalid(self, form):
        if not self.from_popup():
            return super().form_invalid(form)
        errors = form.errors.as_data()
        codes = {e.code for found in errors.values() for e in found}
        if "throttled" in codes:
            text = "Too many attempts. Please try again in 15 minutes."
        elif "__all__" in errors:
            text = "The email or password is not correct."
        else:
            text = "Enter both your email and password."
        return JsonResponse({"ok": False, "message": text}, status=400)

    def from_popup(self):
        return self.for_customers and self.request.headers.get("X-Requested-With") == "fetch"

    def get_initial(self):
        # Pre-fill the email when Google sign-in sent the person here to use their password once.
        return {"username": self.request.GET.get("email", "")[:254]}

    def get_default_redirect_url(self):
        """Without a ?next= address, staff go to the admin panel and customers to their account."""
        if getattr(self, "signing_in_staff", False):
            return reverse("dashboard:overview")
        return super().get_default_redirect_url()

    def form_valid(self, form):
        from apps.dashboard import twofactor
        user = form.get_user()
        self.signing_in_staff = user.is_staff
        if user.is_staff and twofactor.is_enabled(user):
            # Password was right; the session is not signed in until the authenticator code is checked too.
            self.request.session["pending_2fa"] = {"user": user.pk, "backend": user.backend,
                                                   "next": self.get_success_url(), "until": int(time.time()) + 300,
                                                   "tries": 0}
            response = redirect("accounts:login_verify")
        else:
            response = super().form_valid(form)
        return JsonResponse({"ok": True, "redirect": response["Location"]}) if self.from_popup() else response


class LogoutView(auth_views.LogoutView):
    """Signs out, and keeps Google's account chooser closed in this browser until the browser itself is closed."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if google.RETURNING in request.COOKIES:
            response.set_cookie(google.PAUSED, "1", httponly=True, samesite="Lax",
                                secure=settings.SESSION_COOKIE_SECURE)
        return response


@ratelimit("login-code", 10, 600)
def login_verify(request):
    from apps.dashboard import twofactor
    from apps.dashboard.models import LoginEvent
    from apps.core.ratelimit import client_ip
    pending = request.session.get("pending_2fa")
    if not pending or pending["until"] < time.time() or pending["tries"] >= 5:
        request.session.pop("pending_2fa", None)
        messages.info(request, "Please sign in again.")
        return redirect("dashboard:login" if pending and pending.get("next", "").startswith("/dashboard/")
                        else "accounts:login")
    user = User.objects.filter(pk=pending["user"], is_active=True).first()
    error = ""
    if request.method == "POST" and user:
        if twofactor.verify(user, request.POST.get("code", "")):
            request.session.pop("pending_2fa", None)
            request.login_method = pending.get("method", "")
            login(request, user, backend=pending["backend"])
            return redirect(pending["next"])
        pending["tries"] += 1
        request.session["pending_2fa"] = pending
        LoginEvent.objects.create(user=user, email=user.email, success=False, detail="Wrong two-step code",
                                  ip=client_ip(request) or None, user_agent=request.META.get("HTTP_USER_AGENT", "")[:200])
        error = "That code is not right. Use the newest code in your app, or one of your backup codes."
    template = ("dashboard/login_verify.html" if pending["next"].startswith("/dashboard/")
                else "accounts/login_verify.html")  # the admin sign-in keeps its own look
    return render(request, template, {"error": error})


@method_decorator(ratelimit("password-reset", 5, 3600), name="dispatch")
class PasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset.html"
    email_template_name = "emails/password_reset.txt"
    subject_template_name = "emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")

    def form_valid(self, form):
        # SITE_URL, not the request's Host header, so links in emails cannot be forged.
        self.extra_email_context = {"BRAND": site()["BRAND"], "SITE_URL": settings.SITE_URL}
        return super().form_valid(form)


@never_cache
@ratelimit("register", 10, 3600)
def register(request):
    target = request.POST.get("next") or request.GET.get("next", "")
    if not url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        target = ""
    if request.user.is_authenticated:
        return redirect(target or "accounts:dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        messages.success(request, "Welcome. Your account is ready.")
        return redirect(target or "accounts:dashboard")
    return render(request, "accounts/register.html", {
        "form": form, "next": target, "one_tap": google.one_tap(request), "messages_inline": True})


@login_required
def dashboard(request):
    return render(request, "accounts/dashboard.html", {
        "tab": "overview", "orders": request.user.orders.all()[:5],
        "address": request.user.addresses.first(), "order_total": request.user.orders.count()})


@login_required
def orders(request):
    return render(request, "accounts/orders.html", {
        "tab": "orders", "orders": request.user.orders.prefetch_related("items")})


@login_required
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your details were saved.")
        return redirect("accounts:profile")
    from . import social
    linked = {a.provider: a for a in request.user.social_accounts.all()}
    providers = [{"code": code, "label": p["label"], "account": linked.get(code), "ready": social.configured(code),
                  "can_disconnect": social.other_sign_in_methods(request.user, code) > 0}
                 for code, p in social.PROVIDERS.items()]
    return render(request, "accounts/profile.html", {
        "tab": "profile", "form": form, "title": "My details", "google": getattr(request.user, "google", None),
        "google_ready": google.configured(), "has_password": request.user.has_usable_password(),
        "google_can_disconnect": social.other_sign_in_methods(request.user, "google") > 0, "providers": providers})


def data_deletion(request):
    """Public page explaining how to remove data received from Google or Facebook (Meta asks for this URL)."""
    return render(request, "accounts/data_deletion.html")


@login_required
def password(request):
    """Change the password, or set a first one for accounts created with Google (they have none yet)."""
    if not request.user.email:  # signed up with a mobile number: there is no email to use a password with
        messages.info(request, "You log in with a code sent to your mobile number, so there is no password to change.")
        return redirect("accounts:dashboard")
    has_password = request.user.has_usable_password()
    form_class = PasswordChangeForm if has_password else SetPasswordForm
    form = form_class(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)  # keep this session signed in
        messages.success(request, "Password changed." if has_password else "Password set. You can now also sign "
                                                                            "in with your email and password.")
        return redirect("accounts:dashboard")
    return render(request, "accounts/form.html", {
        "tab": "password", "form": form, "title": "Change password" if has_password else "Set a password",
        "intro": "" if has_password else "You signed up with Google. Set a password if you also want to sign in "
                                         "with your email address."})


@login_required
def addresses(request):
    return render(request, "accounts/addresses.html", {"tab": "addresses", "addresses": request.user.addresses.all()})


@login_required
def address_edit(request, pk=None):
    address = get_object_or_404(request.user.addresses, pk=pk) if pk else None
    form = AddressForm(request.POST or None, instance=address, initial=None if address else {"district": "Dhaka"})
    if request.method == "POST" and form.is_valid():
        form.instance.user = request.user
        form.save()
        messages.success(request, "Address saved.")
        return redirect("accounts:addresses")
    return render(request, "accounts/form.html", {
        "tab": "addresses", "form": form, "title": "Edit address" if address else "New address"})


@require_POST
@login_required
def address_delete(request, pk):
    get_object_or_404(request.user.addresses, pk=pk).delete()
    messages.success(request, "Address deleted.")
    return redirect("accounts:addresses")
