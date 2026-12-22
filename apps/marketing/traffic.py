"""Website traffic: page views and unique visitors, counted without storing anything that identifies a person.

Each browser keeps one cookie ("vd") holding only the date of its last visit. On the first page of a day the visit is
counted, together with the date of the visit before it. That is enough to work out unique visitors exactly for any
period: the visits in the period, minus those whose previous visit was also in the period.

Every count belongs to one source, so figures of the public store never include local or preview traffic."""
import ipaddress
import logging
import re
from datetime import date, timedelta

from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import F, Min, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import DailyVisit, VisitReturn

log = logging.getLogger(__name__)
Source = DailyVisit.Source
COOKIE, COOKIE_DAYS = "vd", 400
SKIP = ("/dashboard/", "/admin/", "/static/", "/media/", "/api/", "/payments/", "/search/suggest/")
BOTS = re.compile(r"bot|crawl|spider|slurp|preview|monitor|curl|wget|python|headless|lighthouse", re.I)
PERIODS = [("today", "Today", 1), ("7", "Last 7 Days", 7), ("30", "Last 30 Days", 30)]


def bare_host(value):
    host = value.split("://")[-1].split("/")[0].lower()
    return host.split("]")[0].strip("[") if host.startswith("[") else host.split(":")[0]


def is_local(host):
    if host == "localhost" or host.endswith((".localhost", ".local")) or ("." not in host and ":" not in host):
        return True
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return False


def source_of(host):
    """Which website a request reached: this computer, a preview, or the public store."""
    host = bare_host(host)
    if settings.DEBUG or is_local(host):
        return Source.LOCAL
    own = {bare_host(h) for h in settings.CUSTOM_DOMAINS} or {bare_host(settings.SITE_URL)}
    own |= {h[4:] if h.startswith("www.") else f"www.{h}" for h in own}
    return Source.PREVIEW if settings.PREVIEW_MODE or host not in own else Source.PUBLIC


def is_page_view(request, response):
    """A person opening a page: not a robot, a file, a prefetch, or a piece of a page loaded in the background."""
    if (request.method != "GET" or request.path.startswith(SKIP) or response.status_code != 200
            or not response.get("Content-Type", "").startswith("text/html")):
        return False
    asked = request.headers
    if asked.get("Sec-Fetch-Dest", "document") != "document" or "prefetch" in asked.get("Sec-Purpose", ""):
        return False
    if asked.get("HX-Request") or asked.get("X-Requested-With"):
        return False
    return not BOTS.search(asked.get("User-Agent", ""))


def last_visit(request, today):
    try:
        day = date.fromisoformat(request.COOKIES.get(COOKIE, ""))
    except ValueError:
        return None
    return day if day <= today else None


def add(model, field, **key):
    """Add one to a counter, making its row the first time."""
    step = {field: Coalesce(F(field), 0) + 1}
    if not model.objects.filter(**key).update(**step):
        with transaction.atomic():
            _, created = model.objects.get_or_create(**key, defaults={field: 1})
        if not created:
            model.objects.filter(**key).update(**step)


def count(request, response):
    """Count this page. Counting must never stop a customer from seeing the page."""
    today = timezone.localdate()
    before = last_visit(request, today)
    source = source_of(request.get_host())
    try:
        add(DailyVisit, "page_views", day=today, source=source)
        if before != today:
            add(DailyVisit, "visitors", day=today, source=source)
            if before:
                add(VisitReturn, "visitors", day=today, source=source, previous=before)
    except DatabaseError:
        log.warning("A page view could not be counted", exc_info=True)
        return
    if before != today:
        response.set_cookie(COOKIE, today.isoformat(), max_age=60 * 60 * 24 * COOKIE_DAYS, samesite="Lax",
                            httponly=True, secure=settings.SESSION_COOKIE_SECURE)


# --- Figures ---

def counting_since(source=Source.PUBLIC):
    """First day with page views. Before it, only visitors per single day were recorded."""
    return DailyVisit.objects.filter(source=source, page_views__isnull=False).aggregate(d=Min("day"))["d"]


def figures(start, end, source=Source.PUBLIC, since=None):
    """Unique visitors and page views of a period. Days before counting began are left out of both, because a
    visitor who came back on another of those days cannot be recognised."""
    since = since or counting_since(source)
    if since is None or since > end:
        return {"visitors": 0, "views": 0}
    start = max(start, since)
    rows = DailyVisit.objects.filter(source=source, day__gte=start, day__lte=end).aggregate(
        visits=Sum("visitors"), views=Sum("page_views"))
    again = VisitReturn.objects.filter(source=source, day__gte=start, day__lte=end, previous__gte=start).aggregate(
        n=Sum("visitors"))["n"]
    return {"visitors": max((rows["visits"] or 0) - (again or 0), 0), "views": rows["views"] or 0}


def periods(source=Source.PUBLIC):
    """Today, the last 7 days and the last 30 days, each including today."""
    today, since = timezone.localdate(), counting_since(source)
    out = []
    for key, label, days in PERIODS:
        start = today - timedelta(days=days - 1)
        out.append({"key": key, "label": label, "start": start, "end": today, **figures(start, today, source, since),
                    "partial": since if since and since > start else None})
    return {"rows": out, "since": since}


def daily(start, end, source=Source.PUBLIC):
    """One row a day. views is None where page views were not recorded yet."""
    found = {d: (v, p) for d, v, p in DailyVisit.objects.filter(
        source=source, day__gte=start, day__lte=end).values_list("day", "visitors", "page_views")}
    since = counting_since(source)
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [{"day": d, "visitors": found.get(d, (0, 0))[0],
             "views": (found.get(d, (0, 0))[1] or 0) if since and d >= since else None} for d in days]
