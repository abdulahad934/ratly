import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect


class StaffSessionMiddleware:
    """Signs staff out after a period without activity, so a dashboard left open on a shared computer closes itself."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.is_staff:
            now = int(time.time())
            last = request.session.get("staff_seen", now)
            if now - last > settings.STAFF_IDLE_MINUTES * 60:
                logout(request)
                messages.info(request, "You were signed out after a period without activity.")
                return redirect(f"{settings.LOGIN_URL}?next={request.path}")
            if now - last > 60 or "staff_seen" not in request.session:  # write the session at most once a minute
                request.session["staff_seen"] = now
        return self.get_response(request)
