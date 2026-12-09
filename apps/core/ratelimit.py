"""Small cache-based rate limiter for sensitive forms."""
import hashlib
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render


def client_ip(request):
    count = settings.TRUSTED_PROXY_COUNT
    if count:
        hops = [h.strip() for h in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if h.strip()]
        if len(hops) >= count:
            return hops[-count]
    return request.META.get("REMOTE_ADDR", "")


def hit(key, limit, seconds):
    """Count one attempt; returns True when the limit has been exceeded."""
    key = "rl:" + hashlib.sha256(key.encode()).hexdigest()
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key) > limit
    except ValueError:  # expired between add and incr
        return False


def ratelimit(name, limit, seconds):
    """Limit POST requests per IP address."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST" and hit(f"{name}:{client_ip(request)}", limit, seconds):
                return render(request, "429.html", status=429)
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
