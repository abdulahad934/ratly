"""Business figures, always computed from real records. Money columns are Decimal (BDT).

Definitions (shown on the reports page too):
- Sales / revenue: orders placed in the period that were not cancelled, returned, refunded or left unpaid online.
- Cost of goods: cost price saved on each order line when the order was placed.
- Gross profit: product sales after discounts, minus cost of goods.
- Net profit: gross profit + delivery charges collected - courier charges - expenses.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Max, Q, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncWeek, TruncYear
from django.utils import timezone

from apps.orders.models import Order, OrderItem

S = Order.Status
NOT_SALES = [S.AWAITING_PAYMENT, S.CANCELLED, S.RETURNED, S.REFUNDED]
ZERO = Decimal(0)
MONEY = DecimalField(max_digits=16, decimal_places=2)


def day_start(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def between(field, start, end):
    return {f"{field}__gte": day_start(start), f"{field}__lt": day_start(end + timedelta(days=1))}


def sales(start, end):
    """Orders placed from start to end (inclusive) that count as sales."""
    return Order.objects.exclude(status__in=NOT_SALES).filter(**between("created_at", start, end))


def summary(start, end):
    data = sales(start, end).aggregate(value=Sum("total"), orders=Count("id"))
    value, orders = data["value"] or ZERO, data["orders"]
    collected = Order.objects.filter(payment_status=Order.PaymentStatus.PAID, **between("paid_at", start, end)).aggregate(
        t=Sum("total"))["t"] or ZERO
    return {"value": value, "orders": orders, "average": value / orders if orders else ZERO, "collected": collected}


def daily(start, end, previous=False):
    """Sales per day. previous=True adds the same number of days just before, for comparison."""
    days = (end - start).days + 1
    found = {r["day"]: r for r in sales(start, end).annotate(day=TruncDate("created_at")).order_by().values("day")
             .annotate(value=Sum("total"), orders=Count("id"))}
    rows = [{"day": d, "value": found.get(d, {}).get("value", ZERO), "orders": found.get(d, {}).get("orders", 0)}
            for d in (start + timedelta(days=i) for i in range(days))]
    if previous:
        before_start, before_end = start - timedelta(days=days), start - timedelta(days=1)
        old = {r["day"]: r["value"] for r in sales(before_start, before_end).annotate(day=TruncDate("created_at"))
               .order_by().values("day").annotate(value=Sum("total"))}
        for i, r in enumerate(rows):
            r["previous"] = old.get(before_start + timedelta(days=i), ZERO)
    peak = max([r["value"] for r in rows] + [r.get("previous", ZERO) for r in rows])
    for r in rows:
        r["height"] = f"{r['value'] * 100 / peak:.1f}" if peak else "0"
    return {"rows": rows, "peak": peak, "half": peak / 2}


def ranked(rows):
    """Add a bar width (percentage of the largest) to rows with a value."""
    rows = list(rows)
    peak = max((r["value"] for r in rows), default=0)
    for r in rows:
        r["width"] = f"{r['value'] * 100 / peak:.1f}" if peak else "0"
    return rows


def top_products(start, end, limit=10):
    return ranked(OrderItem.objects.filter(order__in=sales(start, end)).values("name").annotate(
        units=Sum("quantity"), value=Sum(F("unit_price") * F("quantity"))).order_by("-value")[:limit])


def top_selling(start, end, limit=3):
    """Best-selling products by units, with the product itself (photo, SKU, current price) when it still exists."""
    from apps.catalog.models import Product
    rows = list(OrderItem.objects.filter(order__in=sales(start, end)).order_by().values("product_id", "name", "sku")
                .annotate(units=Sum("quantity"), value=Sum(F("unit_price") * F("quantity")))
                .order_by("-units", "-value")[:limit * 3])
    merged = {}
    for r in rows:  # one line per product, even if its name changed since
        key = r["product_id"] or r["name"]
        if key in merged:
            merged[key]["units"] += r["units"]
            merged[key]["value"] += r["value"]
        else:
            merged[key] = dict(r)
    rows = sorted(merged.values(), key=lambda r: (-r["units"], -r["value"]))[:limit]
    products = Product.objects.prefetch_related("images").in_bulk([r["product_id"] for r in rows if r["product_id"]])
    for r in rows:
        r["product"] = products.get(r["product_id"])
    return rows


ORDER_GROUPS = [  # the five groups on the dashboard's "Orders by status" chart
    ("delivered", "Delivered", [S.DELIVERED]),
    ("processing", "Processing", [S.CONFIRMED, S.PROCESSING, S.PACKED, S.SHIPPED]),
    ("pending", "Pending", [S.PENDING, S.AWAITING_PAYMENT]),
    ("cancelled", "Cancelled", [S.CANCELLED]),
    ("returned", "Returned", [S.RETURNED, S.REFUNDED]),
]


def status_groups(counts):
    """counts: status_counts() of a period."""
    total = sum(counts.values())
    rows = []
    for key, label, statuses in ORDER_GROUPS:
        n = sum(counts[s] for s in statuses)
        rows.append({"key": key, "label": label, "count": n, "share": round(n * 100 / total, 1) if total else 0})
    return {"rows": rows, "total": total}


def placed(start, end):
    """Every order placed in the period, whatever happened to it later."""
    return Order.objects.filter(**between("created_at", start, end)).count()


def returned(start, end):
    return Order.objects.filter(status__in=[S.RETURNED, S.REFUNDED], **between("created_at", start, end)).count()


def daily_visitors(start, end):
    from apps.marketing.models import DailyVisit
    found = dict(DailyVisit.objects.filter(source="public", day__gte=start, day__lte=end).values_list("day", "visitors"))
    return [{"day": d, "value": found.get(d, 0)} for d in (start + timedelta(days=i) for i in range((end - start).days + 1))]


def new_customers(start, end):
    from apps.accounts.models import User
    return User.objects.filter(is_staff=False, **between("date_joined", start, end)).count()


def by_method(start, end):
    labels = dict(Order.Method.choices)
    rows = ranked(sales(start, end).order_by().values("payment_method").annotate(
        units=Count("id"), value=Sum("total")).order_by("-value"))
    for r in rows:
        r["name"] = labels[r["payment_method"]]
    return rows


def status_counts(start, end):
    found = dict(Order.objects.filter(**between("created_at", start, end)).order_by().values_list("status").annotate(
        n=Count("id")))
    return {s: found.get(s, 0) for s in S.values}


def visitors(start, end):
    """Daily visitors of the public store added up, for the conversion rate (a browser counts once per day)."""
    from apps.marketing.models import DailyVisit
    return DailyVisit.objects.filter(source="public", day__gte=start, day__lte=end).aggregate(t=Sum("visitors"))["t"] or 0


def customer_growth(start, end):
    from apps.accounts.models import User
    found = dict(User.objects.filter(is_staff=False, **between("date_joined", start, end))
                 .annotate(day=TruncDate("date_joined")).order_by().values_list("day").annotate(n=Count("id")))
    rows = [{"day": d, "value": found.get(d, 0)} for d in (start + timedelta(days=i) for i in range((end - start).days + 1))]
    return rows


def profit_and_loss(start, end):
    from apps.couriers.models import Shipment
    from apps.finance.models import Expense
    orders = sales(start, end)
    o = orders.aggregate(subtotal=Sum("subtotal"), discount=Sum("discount"), delivery=Sum("delivery_charge"),
                         total=Sum("total"), count=Count("id"))
    items = OrderItem.objects.filter(order__in=orders).aggregate(
        cogs=Sum(ExpressionWrapper(F("unit_cost") * F("quantity"), output_field=MONEY)),
        uncosted=Sum("quantity", filter=Q(unit_cost__isnull=True)), units=Sum("quantity"))
    courier = Shipment.objects.filter(order__in=orders).aggregate(t=Sum("charge"))["t"] or ZERO
    expenses = list(Expense.objects.filter(spent_on__gte=start, spent_on__lte=end).values("category").annotate(
        value=Sum("amount")).order_by("-value"))
    labels = dict(Expense.Category.choices)
    for e in expenses:
        e["name"] = labels.get(e["category"], e["category"])
    expense_total = sum((e["value"] for e in expenses), ZERO)
    product_sales = (o["subtotal"] or ZERO) - (o["discount"] or ZERO)
    cogs = items["cogs"] or ZERO
    gross = product_sales - cogs
    net = gross + (o["delivery"] or ZERO) - courier - expense_total
    return {"orders": o["count"], "revenue": o["total"] or ZERO, "product_sales": product_sales,
            "discounts": o["discount"] or ZERO, "delivery": o["delivery"] or ZERO, "cogs": cogs, "gross": gross,
            "gross_margin": round(gross * 100 / product_sales, 1) if product_sales else None,
            "courier": courier, "expenses": expenses, "expense_total": expense_total, "net": net,
            "uncosted_units": items["uncosted"] or 0, "units": items["units"] or 0}


def kpis(start, end):
    """Everything on the executive dashboard, cached for one minute."""
    key = f"kpis:{start}:{end}"
    if (data := cache.get(key)) is not None:
        return data
    from apps.accounts.models import User
    from apps.catalog.models import Inventory, Product
    days = (end - start).days + 1
    now, before = summary(start, end), summary(start - timedelta(days=days), start - timedelta(days=1))
    pnl = profit_and_loss(start, end)
    seen = visitors(start, end)
    data = {
        "revenue": now["value"], "orders": now["orders"], "average": now["average"], "collected": now["collected"],
        "previous_revenue": before["value"], "previous_orders": before["orders"],
        "revenue_change": change(now["value"], before["value"]), "orders_change": change(now["orders"], before["orders"]),
        "net_profit": pnl["net"], "expenses": pnl["expense_total"], "gross": pnl["gross"],
        "uncosted_units": pnl["uncosted_units"],
        "customers": User.objects.filter(is_staff=False).count(),
        "new_customers": User.objects.filter(is_staff=False, **between("date_joined", start, end)).count(),
        "products": Product.objects.filter(status=Product.Status.ACTIVE).count(),
        "visitors": seen, "conversion": round(now["orders"] * 100 / seen, 2) if seen else None,
        "statuses": status_counts(start, end),
        "low_stock": Inventory.objects.filter(quantity__lte=F("low_stock_level"),
                                              variant__product__status=Product.Status.ACTIVE).count(),
        "out_of_stock": Inventory.objects.filter(quantity=0, variant__product__status=Product.Status.ACTIVE).count(),
    }
    cache.set(key, data, 60)
    return data


def change(now, before):
    if not before:
        return None
    return round((Decimal(now) - Decimal(before)) * 100 / Decimal(before), 1)


# --- Report pages: each returns title, columns, rows (plain values) and optional totals ---

GROUPS = {"day": ("Day", None), "week": ("Week starting", TruncWeek), "month": ("Month", TruncMonth),
          "year": ("Year", TruncYear)}


def report_sales(start, end, params):
    group = params.get("group") if params.get("group") in GROUPS else "day"
    label, trunc = GROUPS[group]
    if trunc is None:
        rows = [(r["day"], r["orders"], r["value"]) for r in daily(start, end)["rows"]]
    else:
        tz = timezone.get_current_timezone()
        found = (sales(start, end).annotate(period=trunc("created_at", tzinfo=tz)).order_by("period").values("period")
                 .annotate(orders=Count("id"), value=Sum("total")))
        shown = {"week": "%d %b %Y", "month": "%b %Y", "year": "%Y"}[group]
        rows = [(timezone.localtime(r["period"]).strftime(shown) if hasattr(r["period"], "hour") else r["period"].strftime(shown),
                 r["orders"], r["value"] or ZERO) for r in found]
    return {"columns": [label, "Orders", "Sales (BDT)"], "rows": [list(r) for r in rows],
            "totals": ["Total", sum(r[1] for r in rows), sum((r[2] for r in rows), ZERO)], "group": group}


def report_categories(start, end, params):
    """Sales by the product's current category; items whose product was deleted are grouped as such."""
    found = (OrderItem.objects.filter(order__in=sales(start, end))
             .values("product__category__name", "product__category__parent__name")
             .annotate(units=Sum("quantity"), orders=Count("order", distinct=True),
                       value=Sum(ExpressionWrapper(F("unit_price") * F("quantity"), output_field=MONEY)))
             .order_by("-value"))
    rows = []
    for r in found:
        name = r["product__category__name"]
        if name and r["product__category__parent__name"]:
            name = f'{r["product__category__parent__name"]} / {name}'
        rows.append([name or "Product deleted", r["orders"], r["units"], r["value"] or ZERO])
    return {"columns": ["Category", "Orders", "Units sold", "Sales (BDT)"], "rows": rows,
            "totals": ["Total", "", sum(r[2] for r in rows), sum((r[3] for r in rows), ZERO)]}


def report_products(start, end, params):
    found = (OrderItem.objects.filter(order__in=sales(start, end)).values("sku", "name").annotate(
        units=Sum("quantity"), value=Sum(ExpressionWrapper(F("unit_price") * F("quantity"), output_field=MONEY)),
        cost=Sum(ExpressionWrapper(F("unit_cost") * F("quantity"), output_field=MONEY)),
        returned=Sum("returned_quantity")).order_by("-value")[:500])
    if not params.get("_costs"):
        return {"columns": ["SKU", "Product", "Units sold", "Units returned", "Sales (BDT)"],
                "rows": [[r["sku"], r["name"], r["units"], r["returned"] or 0, r["value"]] for r in found]}
    rows = [[r["sku"], r["name"], r["units"], r["returned"] or 0, r["value"], r["cost"],
             (r["value"] - r["cost"]) if r["cost"] is not None else None] for r in found]
    return {"columns": ["SKU", "Product", "Units sold", "Units returned", "Sales (BDT)", "Cost (BDT)", "Profit (BDT)"],
            "rows": rows}


def report_inventory(start, end, params):
    from apps.catalog.models import Inventory
    found = (Inventory.objects.values(category=Coalesce("variant__product__category__parent__name",
                                                        "variant__product__category__name"))
             .annotate(units=Sum("quantity"),
                       value=Sum(ExpressionWrapper(F("quantity") * F("variant__product__cost_price"), output_field=MONEY)),
                       retail=Sum(ExpressionWrapper(F("quantity") * Coalesce("variant__product__discount_price",
                                                                             "variant__product__price"),
                                                    output_field=MONEY)),
                       low=Count("id", filter=Q(quantity__lte=F("low_stock_level")) & Q(quantity__gt=0)),
                       out=Count("id", filter=Q(quantity=0))).order_by("category"))
    rows = [[r["category"], r["units"] or 0, r["value"] or ZERO, r["retail"] or ZERO, r["low"], r["out"]] for r in found]
    result = {"columns": ["Department", "Units in stock", "Value at cost (BDT)", "Value at selling price (BDT)",
                          "Options low", "Options out"], "rows": rows,
              "totals": ["Total", sum(r[1] for r in rows), sum((r[2] for r in rows), ZERO),
                         sum((r[3] for r in rows), ZERO), sum(r[4] for r in rows), sum(r[5] for r in rows)],
              "note": "Products without a cost price count as zero in the value at cost."}
    if not params.get("_costs"):  # cost figures only for people with finance access
        drop = lambda row: row[:2] + row[3:]  # noqa: E731
        result = {"columns": drop(result["columns"]), "rows": [drop(r) for r in rows],
                  "totals": drop(result["totals"])}
    return result


def report_customers(start, end, params):
    from apps.accounts.models import User
    found = (User.objects.filter(is_staff=False, orders__in=sales(start, end)).annotate(
        orders_in=Count("orders", distinct=True), value=Sum("orders__total"), last=Max("orders__created_at"))
        .order_by("-value")[:200])
    return {"columns": ["Customer", "Orders", "Spent (BDT)", "Last order"],
            "rows": [[u.get_full_name() or u.label, u.orders_in, u.value, u.last] for u in found],
            "note": "Customers with an account. Guest orders appear in the sales report."}


def report_pnl(start, end, params):
    p = profit_and_loss(start, end)
    rows = [["Product sales after discounts", p["product_sales"]], ["Cost of goods sold", -p["cogs"]],
            ["Gross profit", p["gross"]], ["Delivery charges collected", p["delivery"]],
            ["Courier charges", -p["courier"]]]
    rows += [[f"Expense: {e['name']}", -e["value"]] for e in p["expenses"]]
    rows += [["Net profit", p["net"]]]
    note = (f"{p['uncosted_units']} of {p['units']} units sold have no cost price, so profit is overstated. "
            "Add cost prices to your products." if p["uncosted_units"] else "")
    return {"columns": ["Line", "Amount (BDT)"], "rows": rows, "note": note, "pnl": p}


def report_expenses(start, end, params):
    from apps.finance.models import Expense
    found = Expense.objects.filter(spent_on__gte=start, spent_on__lte=end).order_by("-spent_on")
    rows = [[e.spent_on, e.get_category_display(), e.description, e.get_paid_with_display(), e.amount] for e in found]
    return {"columns": ["Date", "Category", "Description", "Paid with", "Amount (BDT)"], "rows": rows,
            "totals": ["Total", "", "", "", sum((r[4] for r in rows), ZERO)]}


def report_payments(start, end, params):
    from apps.payments.models import Payment
    found = (Payment.objects.filter(**between("created_at", start, end)).values("provider", "status")
             .annotate(n=Count("id"), value=Sum("amount")).order_by("provider", "status"))
    labels, states = dict(Order.Method.choices), dict(Payment.Status.choices)
    rows = [[labels.get(r["provider"]), states.get(r["status"]), r["n"], r["value"]] for r in found]
    cod = sales(start, end).filter(payment_method="cod").aggregate(n=Count("id"), value=Sum("total"),
                                                                   paid=Sum("total", filter=Q(payment_status="paid")))
    rows.append(["Cash on Delivery", "Collected", cod["n"], cod["paid"] or ZERO])
    rows.append(["Cash on Delivery", "Ordered", cod["n"], cod["value"] or ZERO])
    from apps.orders.models import Refund
    refunds = Refund.objects.filter(**between("created_at", start, end)).aggregate(n=Count("id"), value=Sum("amount"))
    rows.append(["Refunds", "Sent", refunds["n"], refunds["value"] or ZERO])
    return {"columns": ["Method", "Result", "Count", "Amount (BDT)"], "rows": rows}


def report_couriers(start, end, params):
    from apps.couriers.models import Courier, Shipment
    found = (Shipment.objects.filter(**between("booked_at", start, end)).values("courier").annotate(
        parcels=Count("id"), delivered=Count("id", filter=Q(status="delivered")),
        returned=Count("id", filter=Q(status__in=["returning", "returned"])), charges=Sum("charge"),
        cash=Sum("cod_amount", filter=Q(status="delivered")),
        unsettled=Sum("cod_amount", filter=Q(status="delivered", settlement=None))).order_by("courier"))
    labels = dict(Courier.choices)
    rows = [[labels.get(r["courier"]), r["parcels"], r["delivered"], r["returned"],
             f"{r['delivered'] * 100 / r['parcels']:.0f}%" if r["parcels"] else "", r["charges"] or ZERO,
             r["cash"] or ZERO, r["unsettled"] or ZERO] for r in found]
    return {"columns": ["Courier", "Parcels", "Delivered", "Returned", "Success rate", "Charges (BDT)",
                        "Cash collected (BDT)", "Not yet paid to us (BDT)"], "rows": rows}


def report_returns(start, end, params):
    found = (Order.objects.filter(status__in=[S.CANCELLED, S.RETURNED, S.REFUNDED], **between("created_at", start, end))
             .order_by("-created_at")[:1000])
    rows = [[o.number, o.created_at, o.get_status_display(), o.get_payment_method_display(),
             o.get_payment_status_display(), o.total] for o in found]
    return {"columns": ["Order", "Placed", "Status", "Payment method", "Payment", "Total (BDT)"], "rows": rows,
            "totals": ["Total", "", "", "", "", sum((r[5] for r in rows), ZERO)]}


def report_campaigns(start, end, params):
    from apps.marketing.services import campaign_results
    links, coupons = campaign_results(start, end)
    rows = [[f"Link: {r['utm_campaign'] or '-'}", r["utm_source"] or "-", r["orders"], r["value"]] for r in links]
    rows += [[f"Coupon: {r['coupon_code']}", "", r["orders"], r["value"]] for r in coupons]
    return {"columns": ["Campaign", "Source", "Orders", "Sales (BDT)"], "rows": rows,
            "note": "Link campaigns count orders from visitors who arrived with ?utm_campaign= in the address."}


def by_option(start, end, field, heading, unknown):
    """Units and sales per size or colour, from the options customers really ordered."""
    found = (OrderItem.objects.filter(order__in=sales(start, end)).values(option=F(f"variant__{field}__name")).annotate(
        units=Sum("quantity"), back=Sum("returned_quantity"), orders=Count("order", distinct=True),
        value=Sum(ExpressionWrapper(F("unit_price") * F("quantity"), output_field=MONEY))).order_by("-units", "option"))
    rows = [[r["option"] or unknown, r["orders"], r["units"], r["back"] or 0, r["value"] or ZERO] for r in found]
    return {"columns": [heading, "Orders", "Units sold", "Units returned", "Sales (BDT)"], "rows": rows,
            "totals": ["Total", "", sum(r[2] for r in rows), sum(r[3] for r in rows), sum((r[4] for r in rows), ZERO)]}


def report_sizes(start, end, params):
    return by_option(start, end, "size", "Size (EU)", "No size, or the option was removed")


def report_colours(start, end, params):
    return by_option(start, end, "color", "Colour", "No colour, or the option was removed")


def report_collections(start, end, params):
    from apps.catalog.models import Collection, Product
    items = OrderItem.objects.filter(order__in=sales(start, end))
    rows = []
    for col in Collection.objects.all():
        wanted = col.categories.values("pk")
        members = Product.objects.filter(Q(pk__in=col.products.values("pk")) | Q(category__in=wanted)
                                         | Q(category__parent__in=wanted))
        data = items.filter(product__in=members.values("pk")).aggregate(
            orders=Count("order", distinct=True), units=Sum("quantity"),
            value=Sum(ExpressionWrapper(F("unit_price") * F("quantity"), output_field=MONEY)))
        rows.append([col.name, col.visible_products().count(), data["orders"], data["units"] or 0, data["value"] or ZERO])
    rows.sort(key=lambda r: (-r[4], r[0]))
    return {"columns": ["Collection", "Styles on sale", "Orders", "Units sold", "Sales (BDT)"], "rows": rows,
            "note": "A product can be in several collections, so the rows are not added up."}


def report_restock(start, end, params):
    """Options at or below their low-stock level, with the days the stock lasts at the pace of real sales."""
    from apps.catalog.models import Inventory, Product
    days = (end - start).days + 1
    sold = dict(OrderItem.objects.filter(order__in=sales(start, end), variant__isnull=False).order_by().values(
        "variant").annotate(n=Sum("quantity")).values_list("variant", "n"))
    rows = []
    for inventory in Inventory.objects.filter(variant__product__status=Product.Status.ACTIVE).select_related(
            "variant__product", "variant__size", "variant__color"):
        units = sold.get(inventory.variant_id, 0)
        left = int(inventory.quantity * days / units) if units else None
        if inventory.quantity <= inventory.low_stock_level or (left is not None and left <= 14):
            rows.append([inventory.variant.sku, inventory.variant.product.name, inventory.variant.label or "One size",
                         inventory.quantity, inventory.low_stock_level, units, "No sales yet" if left is None else left])
    rows.sort(key=lambda r: (r[3] > 0, r[6] if isinstance(r[6], int) else 10**6, -r[5], r[0]))
    return {"columns": ["SKU", "Product", "Option", "In stock", "Low at", "Sold in the period", "Days left"], "rows": rows,
            "note": "Options at their low-stock level, or with two weeks or less left at the pace they sold in this period."}


def report_traffic(start, end, params):
    """Website traffic per day, for one source (the public store unless another is chosen)."""
    from apps.marketing import traffic
    source = params.get("source") if params.get("source") in traffic.Source.values else traffic.Source.PUBLIC
    days = traffic.daily(start, end, source)
    total = traffic.figures(start, end, source)
    summary = traffic.periods(source)
    since = summary["since"]
    if since is None:
        note = "Nothing has been counted here yet. Counting starts with the first visit."
    else:
        note = (f"Page views and unique visitors have been counted since {since.day} {since:%b %Y}. On that first day "
                "visitors who came before counting began have no page views.")
        if start < since:
            note += (" Earlier days show visitors per day only, and are not part of the totals: page views were not "
                     "recorded then, and returning visitors could not be recognised.")
    return {"columns": ["Date", "Unique visitors", "Page views", "Pages per visitor"],
            "rows": [[r["day"], r["visitors"], "-" if r["views"] is None else r["views"],
                      f"{r['views'] / r['visitors']:.1f}" if r["views"] and r["visitors"] else "-"] for r in reversed(days)],
            "totals": ["Whole period", total["visitors"], total["views"],
                       f"{total['views'] / total['visitors']:.1f}" if total["visitors"] else "-"],
            "note": note, "source": source, "traffic": summary, "days": days}


REPORTS = {
    "sales": ("Sales", report_sales, "dashboard.view_reports"),
    "categories": ("Sales by category", report_categories, "dashboard.view_reports"),
    "products": ("Product performance", report_products, "dashboard.view_reports"),
    "sizes": ("Sales by size", report_sizes, "dashboard.view_reports"),
    "colours": ("Sales by colour", report_colours, "dashboard.view_reports"),
    "collections": ("Sales by collection", report_collections, "dashboard.view_reports"),
    "traffic": ("Website traffic", report_traffic, "dashboard.view_reports"),
    "restock": ("Low stock and restock", report_restock, "dashboard.view_reports"),
    "inventory": ("Inventory value", report_inventory, "dashboard.view_reports"),
    "customers": ("Top customers", report_customers, "dashboard.view_reports"),
    "pnl": ("Profit and loss", report_pnl, "dashboard.view_finance"),
    "expenses": ("Expenses", report_expenses, "dashboard.view_finance"),
    "payments": ("Payments", report_payments, "dashboard.view_finance"),
    "couriers": ("Couriers", report_couriers, "dashboard.view_reports"),
    "returns": ("Returns and cancellations", report_returns, "dashboard.view_reports"),
    "campaigns": ("Campaigns", report_campaigns, "dashboard.view_reports"),
}


def report_range(params):
    from .filters import get, parse_date
    today = timezone.localdate()
    end = min(parse_date(get(params, "end")) or today, today)
    start = min(parse_date(get(params, "start")) or end - timedelta(days=29), end)
    return max(start, end - timedelta(days=730)), end


def run_report(name, params):
    title, fn, _ = REPORTS[name]
    start, end = report_range(params)
    result = fn(start, end, params)
    result.update(title=f"{title} {start} to {end}", name=name, start=start, end=end)
    return result
