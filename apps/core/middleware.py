from .site import site


class SecurityHeadersMiddleware:
    """Content-Security-Policy: only our own script files may run (no inline JavaScript).
    The shop pages also allow Facebook Pixel and Google Analytics, but only when their IDs are set.
    No page may be shown in a frame, except a page that sets request.allow_same_origin_frame (the staff preview of
    the homepage in Banners & Sliders), which this site alone may frame."""

    POLICY = (
        "default-src 'self'; script-src 'self'{scripts}; style-src 'self' 'unsafe-inline'{styles}; "
        "img-src 'self' data: blob:{images}; font-src 'self'; connect-src 'self'{connect}; frame-src 'self'{frames}; object-src 'none'; "
        "base-uri 'self'; frame-ancestors {ancestors}"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        scripts = images = connect = styles = frames = ""
        if getattr(request, "allow_google_script", False):  # only Log In / Sign Up pages that show Google One Tap
            scripts, styles = " https://accounts.google.com/gsi/client", " https://accounts.google.com/gsi/style"
            frames = connect = " https://accounts.google.com/gsi/"
            response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
        if not request.path.startswith(("/dashboard/", "/admin/", "/account/")):
            tracking = site()["TRACKING"]
            if tracking["pixel"]:
                scripts += " https://connect.facebook.net"
                images += " https://www.facebook.com"
                connect += " https://www.facebook.com https://connect.facebook.net"
            if tracking["ga"]:
                scripts += " https://www.googletagmanager.com"
                images += " https://*.google-analytics.com https://*.googletagmanager.com"
                connect += " https://*.google-analytics.com https://*.analytics.google.com https://www.googletagmanager.com"
        response.headers.setdefault("Content-Security-Policy",
                                    self.POLICY.format(
                                        scripts=scripts, images=images, connect=connect, styles=styles, frames=frames,
                                        ancestors="'self'" if getattr(request, "allow_same_origin_frame", False)
                                        else "'none'"))
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response


class PreviewModeMiddleware:
    """PREVIEW_MODE=True (a temporary demo website): no orders can be placed and no payments started, and search
    engines are asked not to list the site. Everything else works normally. Without PREVIEW_MODE, a request that
    reached the shop on another address than its own domain (such as *.onrender.com) is also marked noindex."""

    BLOCKED_POST = ("/checkout/",)
    BLOCKED_ANY = ("/payments/",)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        from . import seo
        if not settings.PREVIEW_MODE:
            response = self.get_response(request)
            if not seo.indexable_host(request.META.get("HTTP_HOST", "")):  # e.g. the *.onrender.com address
                response.headers["X-Robots-Tag"] = "noindex, nofollow"
            return response
        path = request.path
        if path.startswith(self.BLOCKED_ANY) or (request.method == "POST" and path.startswith(self.BLOCKED_POST)):
            from django.contrib import messages
            from django.shortcuts import redirect
            messages.info(request, "This is a preview of the shop: orders and payments are switched off.")
            return redirect("cart:detail")
        response = self.get_response(request)
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response
