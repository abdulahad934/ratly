from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.db.models import F, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.catalog.models import Inventory, Product, Review
from apps.core.models import ContactMessage
from apps.core.site import site
from apps.orders.models import Order, OrderEvent

from .. import charts, reports, twofactor, widgets
from ..access import staff
from ..audit import audit
from ..common import page
from ..filters import get, parse_date
from ..models import Job

PRESETS = [("today", "Today", 1), ("7", "7 days", 7), ("30", "30 days", 30), ("90", "90 days", 90),
           ("365", "12 months", 365)]


def chosen_range(params):
    today = timezone.localdate()
    start, end = parse_date(get(params, "start")), parse_date(get(params, "end"))
    if start and end and start <= end:
        return max(start, end - timedelta(days=730)), min(end, today), "custom"
    preset = get(params, "range") or "30"
    days = next((d for key, _, d in PRESETS if key == preset), 30)
    return today - timedelta(days=days - 1), today, preset


@staff()
def overview(request):
    start, end, preset = chosen_range(request.GET)
    user = request.user
    rows, shown = widgets.layout(user)
    context = {"start": start, "end": end, "preset": preset, "presets": PRESETS,
               "greeting": greeting(), "query": request.GET.urlencode(),
               "widget_rows": rows, "shown": shown, "span": widgets.SPAN}
    # Only the widgets this person shows are calculated.
    if user.has_perm("dashboard.view_reports"):
        if shown.keys() & {"kpis", "statuses"}:
            context["k"] = reports.kpis(start, end)
        if "methods" in shown:
            context["methods"] = reports.by_method(start, end)
        if "top" in shown:
            context["top"] = reports.top_products(start, end, 8)
    elif "statuses" in shown:
        context["statuses"] = reports.status_counts(start, end)
    if "orders" in shown:
        context["orders"] = Order.objects.only("pk", "number", "full_name", "created_at", "status", "total",
                                               "payment_method", "payment_status")[:8]
    if "low_stock" in shown:
        context["low_stock"] = Inventory.objects.filter(
            quantity__lte=F("low_stock_level"), variant__product__status=Product.Status.ACTIVE).select_related(
            "variant__product", "variant__size", "variant__color").order_by("quantity", "id")[:7]
    context["status_links"] = [(s, label) for s, label in Order.Status.choices if s != "awaiting_payment"]
    return page(request, "dashboard/overview.html", "overview", "Dashboard", context, [])


@require_POST
@staff()
def overview_layout(request):
    """Save which overview widgets this person sees, and their order."""
    if request.POST.get("reset"):
        widgets.reset(request.user)
        messages.success(request, "Dashboard layout reset.")
    else:
        widgets.save(request.user, request.POST.getlist("order"), set(request.POST.getlist("show")))
        messages.success(request, "Dashboard layout saved.")
    return redirect("dashboard:overview")


@staff("orders.view_order")
def activity(request):
    """Latest order events for the live feed on the overview (refreshed every 30 seconds)."""
    events = OrderEvent.objects.select_related("order", "created_by").only(
        "text", "created_at", "is_public", "order__number", "order__total", "order__status",
        "created_by__first_name", "created_by__email")[:12]
    return render(request, "dashboard/_activity.html", {"events": events, "now": timezone.now()})


def greeting():
    hour = timezone.localtime().hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


@staff("dashboard.view_reports")
def overview_charts(request):
    """Loaded after the page appears, so the numbers show first."""
    start, end, _ = chosen_range(request.GET)
    sales = reports.daily(start, end, previous=True)
    growth = reports.customer_growth(start, end)
    return render(request, "dashboard/_overview_charts.html", {
        "sales_chart": charts.line_chart(sales["rows"], title="Sales by day, this period and the one before"),
        "sales_rows": sales["rows"], "growth_chart": charts.bar_chart(growth, title="New customer accounts by day", width=380),
        "growth_total": sum(r["value"] for r in growth), "growth_rows": growth})


@staff()
def search(request):
    """Global search (Ctrl+K): orders, products and customers the user may see."""
    term = get(request.GET, "q")
    groups = []
    if len(term) >= 2:
        user = request.user
        if user.has_perm("orders.view_order"):
            found = Order.objects.filter(Q(number__icontains=term) | Q(phone__icontains=term)
                                         | Q(full_name__icontains=term)).only("pk", "number", "full_name", "total",
                                                                              "status")[:6]
            groups.append(("Orders", [(o.number, f"{o.full_name} · {o.get_status_display()}",
                                       f"/dashboard/orders/{o.pk}/") for o in found]))
        if user.has_perm("catalog.view_product"):
            found = Product.objects.filter(Q(name__icontains=term) | Q(sku__icontains=term) | Q(barcode=term)).only(
                "pk", "name", "sku")[:6]
            groups.append(("Products", [(p.name, p.sku, f"/dashboard/products/{p.pk}/") for p in found]))
        if user.has_perm("accounts.view_user"):
            found = User.objects.filter(is_staff=False).filter(
                Q(email__icontains=term) | Q(first_name__icontains=term) | Q(last_name__icontains=term)
                | Q(profile__phone__icontains=term)).only("pk", "email", "first_name", "last_name")[:6]
            groups.append(("Customers", [(u.get_full_name() or u.email, u.email, f"/dashboard/customers/{u.pk}/")
                                         for u in found]))
        groups = [g for g in groups if g[1]]
    return render(request, "dashboard/_search.html", {"groups": groups, "term": term})


def attention(user):
    """Things that need someone's attention, for this user's permissions. Cached briefly."""
    key = f"notes:{user.pk}"
    items = cache.get(key)
    if items is None:
        items = []
        if user.has_perm("orders.view_order"):
            add(items, Order.objects.filter(status="pending").count(), "order{s} to confirm", "/dashboard/orders/?status=pending", "package")
            add(items, Order.objects.filter(status__in=["confirmed", "processing", "packed"]).count(),
                "order{s} to ship", "/dashboard/orders/?status=open", "truck")
            add(items, Order.objects.filter(payment_status="refund_due").count(), "refund{s} due",
                "/dashboard/orders/?status=refund_due", "undo-2")
        if user.has_perm("catalog.view_inventory"):
            add(items, Inventory.objects.filter(quantity=0, variant__product__status="active").count(),
                "option{s} out of stock", "/dashboard/inventory/?level=out", "circle-alert")
            add(items, Inventory.objects.filter(quantity__gt=0, quantity__lte=F("low_stock_level"),
                                                variant__product__status="active").count(),
                "option{s} low on stock", "/dashboard/inventory/?level=low", "boxes")
        if user.has_perm("catalog.view_review"):
            add(items, Review.objects.filter(is_approved=False).count(), "review{s} to approve",
                "/dashboard/manage/reviews/", "star")
        if user.has_perm("core.view_contactmessage"):
            add(items, ContactMessage.objects.filter(is_handled=False).count(), "message{s} to answer",
                "/dashboard/manage/messages/", "message-square")
        if user.has_perm("couriers.view_shipment"):
            from apps.couriers.models import Shipment
            add(items, Shipment.objects.filter(status="returning").count(), "parcel{s} coming back",
                "/dashboard/shipments/?status=returning", "rotate-ccw")
        if user.is_superuser:
            add(items, Job.objects.filter(status="failed", finished_at__gte=timezone.now() - timedelta(days=2)).count(),
                "background job{s} failed", "/dashboard/backups/", "circle-x")
        cache.set(key, items, 30)
    return items


@staff()
def notifications(request):
    items = attention(request.user)
    return render(request, "dashboard/_notifications.html", {"items": items,
                                                             "total": sum(i["count"] for i in items)})


def add(items, count, text, url, icon):
    if count:
        items.append({"count": count, "text": text.format(s="" if count == 1 else "s"), "url": url, "icon": icon})


# --- My account: two-step sign-in ---

@staff()
def security(request):
    user = request.user
    context = {"enabled": twofactor.is_enabled(user)}
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "start":
            secret = twofactor.start_setup(user)
            uri = twofactor.provisioning_uri(secret, user.email, site()["BRAND"]["name"])
            context.update(setup=True, secret=secret, qr=twofactor.qr_svg(uri))
        elif action == "confirm":
            codes = twofactor.confirm_setup(user, request.POST.get("code", ""))
            if codes is None:
                messages.error(request, "That code did not match. Start again and scan the new code.")
                return redirect("dashboard:security")
            audit(request, "2fa_on", "Turned on two-step sign-in", user)
            context.update(enabled=True, codes=codes)
        elif action == "disable" and context["enabled"]:
            if not twofactor.verify(user, request.POST.get("code", "")):
                messages.error(request, "Enter a current code from your app to turn two-step sign-in off.")
                return redirect("dashboard:security")
            twofactor.disable(user)
            audit(request, "2fa_off", "Turned off two-step sign-in", user)
            messages.success(request, "Two-step sign-in is off.")
            return redirect("dashboard:security")
    return page(request, "dashboard/security.html", "security", "Sign-in security", context,
                [("My account", None), ("Sign-in security", None)])


# --- Downloads built in the background ---

@staff()
def downloads(request):
    jobs = list(Job.objects.filter(created_by=request.user, kind="export")[:30])
    return page(request, "dashboard/downloads.html", "downloads", "Downloads", {
        "jobs": jobs, "waiting": any(j.status in (Job.Status.QUEUED, Job.Status.RUNNING) for j in jobs)})


@staff()
def download(request, pk):
    """Only the person who asked for a file can download it."""
    job = get_object_or_404(Job, pk=pk, created_by=request.user, kind="export", status=Job.Status.DONE)
    folder = (settings.PRIVATE_DIR / "exports").resolve()
    path = (folder / job.file).resolve() if job.file else None
    if path is None or path.parent != folder or not path.is_file():
        raise Http404
    return FileResponse(open(path, "rb"), as_attachment=True, filename=job.file.split("-", 1)[1])
