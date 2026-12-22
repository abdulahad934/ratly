"""Control-centre pages: one page per payment method, notifications, SEO, system health and the homepage."""
import platform
import shutil
import time
from datetime import datetime, timedelta

import django
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone

from apps.accounts.models import CustomerProfile, User
from apps.catalog.models import Category, Collection, Product
from apps.core import home_sections
from apps.core.models import Banner, GalleryImage, SiteSettings
from apps.core.site import clear as clear_site_cache, load_settings
from apps.orders.models import Order
from apps.payments.gateways import payment_methods
from apps.payments.models import Payment

from ..access import staff, superuser
from ..audit import audit
from ..backup import backup_files
from ..common import page
from ..models import Job, LoginEvent, TwoFactor
from ..reports import NOT_SALES, ZERO, between
from .admin import log_tabs
from .home import PRESETS, attention, chosen_range

METHOD_CODES = ("bkash", "nagad", "cod")


@staff("payments.view_payment")
def payment_method(request, code):
    """bKash, Nagad or Cash on Delivery: set-up status, figures for the period and the latest activity."""
    if code not in METHOD_CODES:
        raise Http404
    start, end, preset = chosen_range(request.GET)
    info = next(m for m in payment_methods() if m["code"] == code)
    period = Order.objects.filter(payment_method=code, **between("created_at", start, end))
    counted = period.exclude(status__in=NOT_SALES).aggregate(orders=Count("id"), value=Sum("total"))
    by_payment = list(period.values("payment_status").annotate(orders=Count("id"), value=Sum("total"))
                      .order_by("payment_status"))
    labels = dict(Order.PaymentStatus.choices)
    for row in by_payment:
        row["label"] = labels.get(row["payment_status"], row["payment_status"])
    context = {"code": code, "info": info, "start": start, "end": end, "preset": preset, "presets": PRESETS,
               "orders": counted["orders"], "value": counted["value"] or ZERO, "by_payment": by_payment}
    if code == "cod":
        open_cod = Order.objects.filter(payment_method="cod", payment_status=Order.PaymentStatus.UNPAID)
        context.update(
            with_courier=open_cod.filter(status=Order.Status.SHIPPED).aggregate(orders=Count("id"), value=Sum("total")),
            to_settle=open_cod.filter(status=Order.Status.DELIVERED).aggregate(orders=Count("id"), value=Sum("total")),
            blocked=CustomerProfile.objects.filter(cod_blocked=True).count(),
            recent=period.only("pk", "number", "full_name", "created_at", "status", "total", "payment_status")[:15])
    else:
        attempts = Payment.objects.filter(provider=code, **between("created_at", start, end))
        results = {r["status"]: r for r in attempts.values("status").annotate(n=Count("id"), value=Sum("amount"))}
        tried = sum(r["n"] for r in results.values())
        ok = results.get(Payment.Status.SUCCESS, {}).get("n", 0)
        context.update(results=[(label, results.get(value, {"n": 0, "value": None})) for value, label in Payment.Status.choices],
                       success_rate=round(ok * 100 / tried, 1) if tried else None,
                       recent=attempts.select_related("order")[:15])
    title = info["label"]
    return page(request, "dashboard/payment_method.html", code, title, context, [("Payment methods", "/dashboard/payments/"), (title, None)])


@staff()
def notifications_page(request):
    items = attention(request.user)
    return page(request, "dashboard/notifications.html", "notifications", "Notifications",
                {"items": items, "total": sum(i["count"] for i in items), "tabs": log_tabs(request.user, "notes")},
                [("Notifications", None)])


@staff("catalog.view_product")
def seo(request):
    """Where search-engine text is missing, with links to fill it in."""
    live = Product.objects.filter(status=Product.Status.ACTIVE)
    missing = live.filter(Q(seo_title="") | Q(seo_description="")).only("pk", "name", "seo_title", "seo_description")
    s = load_settings()
    categories = Category.objects.filter(is_active=True)
    cat_fields = {f.name for f in Category._meta.get_fields()}
    cats_missing = (categories.filter(Q(description="")) if "description" in cat_fields else categories.none())
    context = {
        "site": s, "preview": settings.PREVIEW_MODE,
        "products_total": live.count(), "products_missing": missing.count(),
        "products_done": live.count() - missing.count(), "missing": missing.order_by("name")[:50],
        "categories_total": categories.count(), "categories_missing": cats_missing.count(),
        "cats": cats_missing.only("pk", "name")[:30],
        "collections_missing": Collection.objects.filter(description="").count(),
        "images_without_alt": GalleryImage.objects.filter(is_active=True, alt_text="").count(),
        "site_url": settings.SITE_URL,
    }
    return page(request, "dashboard/seo.html", "seo", "SEO", context, [("SEO", None)])


def _check(label, ok, detail, level="bad"):
    return {"label": label, "ok": bool(ok), "detail": detail, "level": "ok" if ok else level}


@superuser
def health(request):
    """Security and system health: read-only checks. Nothing here changes the server."""
    started = time.perf_counter()
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    db_ms = round((time.perf_counter() - started) * 1000, 1)
    executor = MigrationExecutor(connection)
    pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    now = timezone.now()
    newest = max((f.stat().st_mtime for f in backup_files()), default=None)
    last_backup = datetime.fromtimestamp(newest, tz=timezone.get_current_timezone()) if newest else None
    failed_jobs = Job.objects.filter(status="failed", finished_at__gte=now - timedelta(days=7)).count()
    queued = Job.objects.filter(status="queued", run_after__lte=now - timedelta(minutes=10)).count()
    staff = User.objects.filter(is_staff=True, is_active=True)
    with_2fa = TwoFactor.objects.filter(confirmed=True, user__in=staff).count()
    failed_logins = LoginEvent.objects.filter(success=False, created_at__gte=now - timedelta(days=1)).count()
    try:
        disk = shutil.disk_usage(settings.MEDIA_ROOT)
        free_pct = round(disk.free * 100 / disk.total, 1)
        disk_line = f"{disk.free / 1e9:.1f} GB free of {disk.total / 1e9:.1f} GB ({free_pct}%)"
    except OSError:
        free_pct, disk_line = None, "Could not read the disk."
    cache_ok = False
    try:
        cache.set("health-check", "1", 10)
        cache_ok = cache.get("health-check") == "1"
    except Exception:  # noqa: BLE001 - any cache failure is reported, not raised
        cache_ok = False
    methods = {m["code"]: m for m in payment_methods()}
    security = [
        _check("Debug mode off", not settings.DEBUG, "DEBUG is off." if not settings.DEBUG else
               "DEBUG is on. Fine on this computer, never on the live server."),
        _check("HTTPS enforced", getattr(settings, "SECURE_SSL_REDIRECT", False), "Visitors are sent to https." if
               getattr(settings, "SECURE_SSL_REDIRECT", False) else "Not enforced (normal on this computer).", "warn"),
        _check("Secure cookies", settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE,
               "Session and form cookies are sent over https only." if settings.SESSION_COOKIE_SECURE else
               "Cookies may travel over http (normal on this computer).", "warn"),
        _check("HSTS", getattr(settings, "SECURE_HSTS_SECONDS", 0) > 0,
               f"{getattr(settings, 'SECURE_HSTS_SECONDS', 0)} seconds.", "warn"),
        _check("Two-step sign-in for staff", with_2fa == staff.count() and staff.exists(),
               f"{with_2fa} of {staff.count()} active staff accounts use it.", "warn"),
        _check("Failed sign-ins (24 hours)", failed_logins < 20, f"{failed_logins} failed attempts.", "warn"),
        _check("Search engines", True, "Blocked: this is a preview website." if settings.PREVIEW_MODE else "Allowed."),
    ]
    system = [
        _check("Database", True, f"{connection.vendor} answered in {db_ms} ms."),
        _check("Database changes applied", not pending, "All migrations applied." if not pending else
               f"{len(pending)} migration(s) waiting: run the deploy script."),
        _check("Cache", cache_ok, "Working." if cache_ok else "The cache did not answer."),
        _check("Background jobs", not queued and not failed_jobs,
               f"{failed_jobs} failed in the last 7 days, {queued} waiting longer than 10 minutes.", "warn"),
        _check("Last backup", last_backup and last_backup >= now - timedelta(days=2),
               last_backup.strftime("%d %b %Y %H:%M") if last_backup else "No backup file yet.", "warn"),
        _check("Disk space", free_pct is None or free_pct > 10, disk_line, "warn"),
        _check("bKash", methods["bkash"]["available"], "Configured." if methods["bkash"]["available"] else
               "Not configured: hidden at checkout.", "warn"),
        _check("Nagad", methods["nagad"]["available"], "Configured." if methods["nagad"]["available"] else
               "Not configured: hidden at checkout.", "warn"),
        _check("Email", "console" not in settings.EMAIL_BACKEND and "locmem" not in settings.EMAIL_BACKEND,
               settings.EMAIL_BACKEND.rsplit(".", 2)[-2] + " backend.", "warn"),
    ]
    versions = {"Python": platform.python_version(), "Django": django.get_version(), "Server time": timezone.localtime()}
    return page(request, "dashboard/health.html", "health", "Security and system health",
                {"security": security, "system": system, "versions": versions}, [("System health", None)])


@staff("core.change_banner")
def homepage(request):
    """Homepage control centre: switch sections on or off, change their order, jump to their content."""
    s = load_settings()
    if request.method == "POST":
        order = request.POST.getlist("order")
        on = set(request.POST.getlist("on"))
        before = home_sections.enabled(s.home_sections)
        s.home_sections = home_sections.clean([{"key": k, "on": k in on} for k in order])
        s.save(update_fields=["home_sections"])
        clear_site_cache()
        audit(request, "homepage_change", "Changed the homepage sections", s,
              {"sections": (", ".join(before), ", ".join(home_sections.enabled(s.home_sections)))})
        messages.success(request, "Homepage saved. The shop shows the new order straight away.")
        return redirect("dashboard:homepage")
    counts = {
        "hero": Banner.objects.filter(placement=Banner.Placement.HERO, is_active=True).count(),
        "stories": Banner.objects.filter(placement=Banner.Placement.EDITORIAL, is_active=True).count(),
        "promo": Banner.objects.filter(placement=Banner.Placement.PROMO, is_active=True).count(),
        "trending": Category.objects.filter(is_trending=True, is_active=True).exclude(image="").count(),
        "new_arrivals": Product.objects.filter(status=Product.Status.ACTIVE, is_new_arrival=True).count(),
        "best_sellers": Product.objects.filter(status=Product.Status.ACTIVE, is_bestseller=True).count(),
        "collections": Collection.objects.filter(is_featured=True).count(),
        "gallery": GalleryImage.objects.filter(is_active=True).count(),
    }
    descriptions = {key: text for key, _, text, _ in home_sections.SECTIONS}
    rows = [{**item, "label": home_sections.LABELS[item["key"]], "text": descriptions[item["key"]],
             "count": counts.get(item["key"])} for item in home_sections.clean(s.home_sections)
            if item["on"] or item["key"] not in home_sections.OLD_KEYS]
    return page(request, "dashboard/homepage.html", "homepage", "Homepage", {"rows": rows, "settings": s},
                [("Homepage", None)])
