"""CSV and Excel downloads. Small ones are sent at once; large ones are built in the background
(Dashboard > Downloads) so the page never hangs. Every download is written to the audit log."""
import csv
import io
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Max, Q, Sum
from django.http import HttpResponse
from django.utils import timezone

INSTANT_LIMIT = 3000  # rows; above this the file is built in the background
MAX_ROWS = 200_000


def safe_cell(value):
    """Stop spreadsheet programs from running customer text as a formula."""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return value
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if timezone.is_aware(value) else value.strftime(
            "%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in "=+-@\t\r" and text else text


@dataclass
class Dataset:
    title: str
    perms: tuple
    columns: list
    rows: object  # function(params) -> (queryset or list, function(obj) -> row)
    personal: bool = False  # contains names, phones or addresses
    extra: dict = field(default_factory=dict)


def _orders(params):
    from apps.orders.models import Order
    from .filters import order_filter
    found = order_filter(Order.objects.all(), params).select_related("user").order_by("-created_at")
    return found, lambda o: [o.number, o.created_at, o.full_name, o.phone, o.email, o.address, o.area, o.district,
                             o.get_status_display(), o.get_payment_method_display(), o.get_payment_status_display(),
                             o.subtotal, o.discount, o.delivery_charge, o.total, o.coupon_code, o.utm_campaign]


def _products(params):
    from apps.catalog.models import Product
    from .filters import product_filter
    found = product_filter(Product.objects.select_related("category__parent"), params).annotate(
        stock_total=Sum("variants__inventory__quantity")).order_by("name")
    costs = params.get("_costs")
    return found, lambda p: [p.sku, p.name, str(p.category), p.price, p.discount_price, p.cost_price if costs else "",
                             p.status,
                             p.barcode, p.stock_total or 0, "yes" if p.is_featured else "", "yes" if p.is_new_arrival else "",
                             "yes" if p.is_bestseller else "", p.seo_title, p.seo_description, p.description]


def _stock(params):
    from apps.catalog.models import Inventory
    found = Inventory.objects.select_related("variant__product", "variant__size", "variant__color").order_by(
        "variant__product__name", "variant_id")
    if params.get("low"):
        from django.db.models import F
        found = found.filter(quantity__lte=F("low_stock_level"))
    costs = params.get("_costs")
    return found, lambda i: [i.variant.sku, i.variant.product.name, i.variant.label, i.quantity, i.low_stock_level,
                             i.variant.product.cost_price if costs else "",
                             (i.variant.product.cost_price or 0) * i.quantity if costs else ""]


def _customers(params):
    from apps.accounts.models import User
    from .reports import NOT_SALES
    found = User.objects.filter(is_staff=False).select_related("profile").annotate(
        order_count=Count("orders", filter=~Q(orders__status__in=NOT_SALES)),
        spent=Sum("orders__total", filter=~Q(orders__status__in=NOT_SALES)),
        last_order=Max("orders__created_at")).order_by("-date_joined")
    return found, lambda u: [u.email, u.get_full_name(), getattr(getattr(u, "profile", None), "phone", ""),
                             u.date_joined, u.order_count, u.spent or 0, u.last_order, "yes" if u.is_active else "no"]


DATASETS = {
    "orders": Dataset("Orders", ("orders.view_order", "dashboard.export_data", "dashboard.export_customers"),
                      ["Order", "Date", "Customer", "Mobile", "Email", "Address", "Area", "District", "Status",
                       "Payment method", "Payment status", "Subtotal", "Discount", "Delivery", "Total", "Coupon",
                       "Campaign"], _orders, personal=True),
    "products": Dataset("Products", ("catalog.view_product", "dashboard.export_data"),
                        ["sku", "name", "category", "price", "discount_price", "cost_price", "status", "barcode",
                         "stock", "featured", "new_arrival", "bestseller", "seo_title", "seo_description",
                         "description"], _products),
    "stock": Dataset("Stock", ("catalog.view_inventory", "dashboard.export_data"),
                     ["SKU", "Product", "Option", "In stock", "Low stock level", "Cost price", "Stock value"], _stock),
    "customers": Dataset("Customers", ("accounts.view_user", "dashboard.export_customers"),
                         ["Email", "Name", "Mobile", "Joined", "Orders", "Spent", "Last order", "Active"], _customers,
                         personal=True),
}


def report_dataset(name, params):
    """Reports from reports.REPORTS, as (title, columns, rows)."""
    from .reports import run_report
    result = run_report(name, params)
    return result["title"], result["columns"], result["rows"]


def collect(kind, name, params):
    """(title, columns, iterable of rows, count)."""
    if kind == "report":
        title, columns, rows = report_dataset(name, params)
        return title, columns, rows, len(rows)
    dataset = DATASETS[name]
    found, to_row = dataset.rows(params)
    total = found.count() if hasattr(found, "count") and not isinstance(found, list) else len(found)
    iterator = found.iterator(chunk_size=2000) if hasattr(found, "iterator") else found
    return dataset.title, dataset.columns, (to_row(o) for o in iterator), total


def render_file(fmt, title, columns, rows):
    """bytes of a CSV or XLSX file."""
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font
        book = Workbook(write_only=True)
        sheet = book.create_sheet(title[:31])
        header = []
        for c in columns:
            from openpyxl.cell import WriteOnlyCell
            cell = WriteOnlyCell(sheet, value=c)
            cell.font = Font(bold=True)
            header.append(cell)
        sheet.append(header)
        for n, row in enumerate(rows):
            if n >= MAX_ROWS:
                break
            sheet.append([safe_cell(v) for v in row])
        out = io.BytesIO()
        book.save(out)
        return out.getvalue()
    out = io.StringIO()
    out.write("﻿")  # so Excel reads Bangla and the taka sign correctly
    writer = csv.writer(out)
    writer.writerow(columns)
    for n, row in enumerate(rows):
        if n >= MAX_ROWS:
            break
        writer.writerow([safe_cell(v) for v in row])
    return out.getvalue().encode("utf-8")


CONTENT_TYPES = {"csv": "text/csv; charset=utf-8",
                 "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def file_name(title, fmt):
    return f"{title.lower().replace(' ', '-')}-{timezone.localdate()}.{fmt}"


def respond(request, kind, name, params, fmt):
    """Send the file now, or queue it and return None."""
    from .audit import audit
    from .jobs import enqueue
    fmt = fmt if fmt in CONTENT_TYPES else "csv"
    # Cost prices and profit only for people who may see finance figures.
    params = {**params, "_costs": request.user.has_perm("dashboard.view_finance")}
    title, columns, rows, total = collect(kind, name, params)
    audit(request, "export", f"Downloaded {title} ({total} rows, {fmt.upper()})", changes={})
    if total > INSTANT_LIMIT:
        enqueue("export", {"kind": kind, "name": name, "params": params, "format": fmt}, request.user)
        return None
    response = HttpResponse(render_file(fmt, title, columns, rows), content_type=CONTENT_TYPES[fmt])
    response["Content-Disposition"] = f'attachment; filename="{file_name(title, fmt)}"'
    response["Cache-Control"] = "no-store"
    return response


def build_export_file(job):
    p = job.params
    title, columns, rows, _ = collect(p["kind"], p["name"], p["params"])
    folder = settings.PRIVATE_DIR / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{job.pk}-{file_name(title, p['format'])}"
    (folder / name).write_bytes(render_file(p["format"], title, columns, rows))
    return name


def delete_old_exports(days=2):
    folder = settings.PRIVATE_DIR / "exports"
    removed = 0
    for f in folder.glob("*") if folder.exists() else []:
        if time.time() - f.stat().st_mtime > days * 86400:
            f.unlink(missing_ok=True)
            removed += 1
    return removed
