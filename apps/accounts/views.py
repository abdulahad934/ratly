import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash, views as auth_views
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.ratelimit import ratelimit
from apps.core.site import site

from django.utils.http import urlsafe_base64_decode

from . import verification
from .forms import AddressForm, LoginForm, ProfileForm, RegisterForm
from .models import CustomerProfile, User


@method_decorator(ratelimit("login", 10, 600), name="dispatch")
class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm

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
                                                   "tries": 0, "remember": form.cleaned_data.get("remember", True)}
            return redirect("accounts:login_verify")
        if not user.is_staff and verification.must_confirm(user):
            # The password was right, so saying this does not reveal anything to a stranger.
            form.add_error(None, "Please confirm your email address first: open the link we emailed you. "
                                 "No email? Use \"Send the link again\" below.")
            self.extra_context = {"show_resend": True}
            return self.form_invalid(form)
        response = super().form_valid(form)
        remember(self.request, form.cleaned_data.get("remember"))
        return response


def remember(request, keep):
    """Ticked "Remember me": stay signed in for SESSION_COOKIE_AGE. Unticked: until the browser is closed."""
    request.session.set_expiry(None if keep else 0)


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
            remember(request, pending.get("remember", True))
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


@ratelimit("register", 10, 3600)
def register(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    confirm = verification.required()
    form = RegisterForm(request.POST or None, hide_existing=confirm)
    if request.method == "POST" and form.is_valid():
        if confirm:
            # The same answer whether or not the email already has an account; only the owner's inbox differs.
            if form.existing_user:
                verification.send_already_registered(form.existing_user)
            else:
                user = form.save()
                CustomerProfile.objects.filter(user=user).update(verification_required=True)
                verification.send_link(user)
            request.session["verify_email"] = form.cleaned_data["email"]
            return redirect("accounts:verify_sent")
        login(request, form.save(), backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Welcome. Your account is ready.")
        target = request.POST.get("next", "")
        safe = url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure())
        return redirect(target if safe else "accounts:dashboard")
    return render(request, "accounts/register.html", {
        "form": form, "next": request.POST.get("next") or request.GET.get("next", "")})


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
    from . import google, social
    linked = {a.provider: a for a in request.user.social_accounts.all()}
    providers = [{"code": code, "label": p["label"], "account": linked.get(code), "ready": social.configured(code),
                  "can_disconnect": social.other_sign_in_methods(request.user, code) > 0}
                 for code, p in social.PROVIDERS.items()]
    return render(request, "accounts/profile.html", {
        "tab": "profile", "form": form, "title": "My details", "google": getattr(request.user, "google", None),
        "google_ready": google.configured(), "has_password": request.user.has_usable_password(),
        "google_can_disconnect": social.other_sign_in_methods(request.user, "google") > 0, "providers": providers,
        "email_verified": verification.is_verified(request.user), "can_send_mail": verification.required()})


def verify_sent(request):
    """"Check your email" after registering (shown whether or not the email already had an account)."""
    return render(request, "accounts/verify_sent.html", {"email": request.session.get("verify_email", "")})


@ratelimit("verify-email", 20, 3600)
def verify_email(request, uidb64, token):
    """The link from the confirmation email: confirms the address and signs the customer in."""
    try:
        user = User.objects.get(pk=urlsafe_base64_decode(uidb64).decode(), is_active=True)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        user = None
    if user is None or not verification.tokens.check_token(user, token):
        return render(request, "accounts/verify_invalid.html", status=400)
    verification.mark_verified(user)
    request.session.pop("verify_email", None)
    if user.is_staff:  # staff sign in on the admin page, with their own checks
        messages.success(request, "Email address confirmed.")
        return redirect("dashboard:login")
    if not request.user.is_authenticated or request.user.pk != user.pk:
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    messages.success(request, "Email address confirmed. Welcome!")
    return redirect("accounts:dashboard")


@require_POST
@ratelimit("verify-resend", 5, 3600)
def verify_resend(request):
    """Send the confirmation link again. Always the same answer, so it does not reveal who has an account."""
    email = (request.user.email if request.user.is_authenticated
             else str(request.POST.get("email", "") or request.session.get("verify_email", ""))).strip().lower()
    user = User.objects.filter(email__iexact=email, is_active=True).first() if email else None
    if user and not verification.is_verified(user):
        verification.send_link(user)
    messages.success(request, "If that email needs confirming, a new link is on its way. It can take a few minutes.")
    return redirect("accounts:profile" if request.user.is_authenticated else "accounts:verify_sent")


def data_deletion(request):
    """Public page explaining how to remove data received from Google, Facebook or LinkedIn (Meta asks for it)."""
    return render(request, "accounts/data_deletion.html")


@login_required
def password(request):
    """Change the password, or set a first one for accounts created with Google (they have none yet)."""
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
