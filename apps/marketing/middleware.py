import re

from django.db.models import F
from django.utils import timezone

from .models import DailyVisit

SKIP = ("/dashboard/", "/admin/", "/static/", "/media/", "/api/", "/payments/", "/search/suggest/")
BOTS = re.compile(r"bot|crawl|spider|slurp|preview|monitor|curl|wget|python|headless|lighthouse", re.I)
UTM = re.compile(r"^[\w\-.]{1,80}$", re.ASCII)


class VisitMiddleware:
    """Counts visitors per day (one count per browser per day, nothing personal stored) for the conversion rate,
    and remembers which campaign link brought the visitor, so orders can be credited to it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (request.method != "GET" or request.path.startswith(SKIP) or response.status_code != 200
                or not response.get("Content-Type", "").startswith("text/html")):
            return response
        today = timezone.localdate().isoformat()
        if request.COOKIES.get("vd") != today and not BOTS.search(request.META.get("HTTP_USER_AGENT", "")):
            updated = DailyVisit.objects.filter(day=today).update(visitors=F("visitors") + 1)
            if not updated:
                _, created = DailyVisit.objects.get_or_create(day=today, defaults={"visitors": 1})
                if not created:
                    DailyVisit.objects.filter(day=today).update(visitors=F("visitors") + 1)
            response.set_cookie("vd", today, max_age=60 * 60 * 26, samesite="Lax", httponly=True)
        source, campaign = request.GET.get("utm_source", ""), request.GET.get("utm_campaign", "")
        if (source or campaign) and UTM.match(source or "x") and UTM.match(campaign or "x"):
            response.set_cookie("src", f"{source[:60]}|{campaign[:80]}", max_age=60 * 60 * 24 * 30, samesite="Lax",
                                httponly=True)
        return response


def campaign_from(request):
    """(utm_source, utm_campaign) remembered for this visitor, for a new order."""
    value = request.COOKIES.get("src", "")
    source, _, campaign = value.partition("|")
    if (source and not UTM.match(source)) or (campaign and not UTM.match(campaign)):
        return "", ""
    return source[:60], campaign[:80]
