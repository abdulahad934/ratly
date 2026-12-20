"""The admin panel's own sign-in page. It uses the shop's login checks (rate limits, two-step codes, sign-in log)
but only lets staff accounts through: customers are told to use the shop's sign-in instead."""
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.accounts.views import LoginView


class AdminLoginView(LoginView):
    for_customers = False
    template_name = "dashboard/login.html"
    redirect_authenticated_user = False

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_staff:
            return redirect(self.get_success_url())
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        target = self.request.POST.get("next") or self.request.GET.get("next") or ""
        safe = url_has_allowed_host_and_scheme(target, {self.request.get_host()}, self.request.is_secure())
        return target if safe and target.startswith("/dashboard/") else reverse("dashboard:overview")

    def form_valid(self, form):
        user = form.get_user()
        if not user.is_staff:
            from apps.core.ratelimit import client_ip
            from ..models import LoginEvent
            LoginEvent.objects.create(user=user, email=user.email, success=False, detail="Not a staff account",
                                      ip=client_ip(self.request) or None,
                                      user_agent=self.request.META.get("HTTP_USER_AGENT", "")[:200])
            form.add_error(None, "This is a customer account, so it cannot open the admin panel. "
                                 "Ask the shop owner to give it a staff role.")
            return self.form_invalid(form)
        return super().form_valid(form)


@require_POST
def switch_account(request):
    """Sign out and come back to the admin sign-in page (used from the 'no access' page)."""
    logout(request)
    messages.info(request, "Signed out. Sign in with a staff account.")
    return redirect("dashboard:login")


def denied(request, exception=None):
    """403 page: dashboard-styled for /dashboard/ addresses, the shop's own page elsewhere."""
    if request.path.startswith("/dashboard/"):
        return render(request, "dashboard/denied.html", {"staff": request.user.is_authenticated and
                                                         request.user.is_staff}, status=403)
    return render(request, "403.html", status=403)
