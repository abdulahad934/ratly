"""Audit trail and sign-in history."""
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver
from django.forms.models import model_to_dict

from apps.core.ratelimit import client_ip

from .models import AuditLog, LoginEvent

SECRET_FIELDS = {"password", "secret", "backup_codes", "token"}


def audit(request, action, summary, obj=None, changes=None):
    user = getattr(request, "user", None) if request is not None else None
    signed_in = user is not None and user.is_authenticated
    return AuditLog.objects.create(
        user=user if signed_in else None, user_label=user.email if signed_in else "system", action=action[:40],
        object_type=obj._meta.verbose_name.capitalize()[:60] if obj is not None else "",
        object_id=str(obj.pk)[:40] if obj is not None and obj.pk is not None else "", summary=summary[:250],
        changes=_clean(changes or {}), ip=(client_ip(request) or None) if request is not None else None)


def _clean(changes):
    return {k: ["(hidden)", "(hidden)"] if any(s in k for s in SECRET_FIELDS) else [_text(a), _text(b)]
            for k, (a, b) in changes.items()}


def _text(value):
    text = ", ".join(map(str, value)) if isinstance(value, (list, tuple, set)) else str(value)
    return text if len(text) <= 300 else text[:297] + "..."


def snapshot(obj, fields=None):
    from django.db.models.fields.files import FieldFile
    data = model_to_dict(obj, fields=fields)
    return {k: (v.name or "" if isinstance(v, FieldFile)  # files: the stored name, so a new upload shows as a change
                else sorted(str(x) for x in v) if isinstance(v, (list, tuple)) else "" if v is None else str(v))
            for k, v in data.items()}


def diff(before, after):
    return {k: (before.get(k, ""), after.get(k, "")) for k in after if before.get(k, "") != after.get(k, "")}


@receiver(user_logged_in)
def logged_in(sender, request, user, **kwargs):
    LoginEvent.objects.create(user=user, email=user.label, success=True, detail=getattr(request, "login_method", ""),
                              ip=client_ip(request) or None,
                              user_agent=request.META.get("HTTP_USER_AGENT", "")[:200])


@receiver(user_login_failed)
def login_failed(sender, credentials, request=None, **kwargs):
    if request is None:
        return
    LoginEvent.objects.create(email=str(credentials.get("username", ""))[:254], success=False,
                              detail="Wrong email or password", ip=client_ip(request) or None,
                              user_agent=request.META.get("HTTP_USER_AGENT", "")[:200])
