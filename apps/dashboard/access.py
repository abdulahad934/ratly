from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import reverse


def check_staff(request, *perms):
    """Staff only; each section also needs its own Django permission. Returns a login redirect if signed out."""
    user = request.user
    if not user.is_authenticated:
        return redirect_to_login(request.get_full_path(), reverse("dashboard:login"))
    if not user.is_staff or not user.has_perms(perms):
        raise PermissionDenied
    return None


def staff(*perms):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            return check_staff(request, *perms) or view(request, *args, **kwargs)
        return wrapped
    return decorator


def superuser(view):
    """Staff accounts, backups and sign-in history: the owner (Super Admin) only."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        denied = check_staff(request)
        if denied:
            return denied
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped
