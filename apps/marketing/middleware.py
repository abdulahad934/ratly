import re

from . import traffic

UTM = re.compile(r"^[\w\-.]{1,80}$", re.ASCII)


class VisitMiddleware:
    """Counts page views and visitors (see traffic.py; nothing personal is stored) and remembers which campaign
    link brought the visitor, so orders can be credited to it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (request.method != "GET" or request.path.startswith(traffic.SKIP) or response.status_code != 200
                or not response.get("Content-Type", "").startswith("text/html")):
            return response
        if traffic.is_page_view(request, response):
            traffic.count(request, response)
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
