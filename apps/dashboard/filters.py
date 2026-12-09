"""Filters shared by the dashboard tables and their downloads. `params` is request.GET or a plain dict."""
from datetime import date, datetime, time, timedelta

from django.core.paginator import Paginator
from django.db.models import F, Q, Sum
from django.utils import timezone


def get(params, key):
    value = params.get(key, "")
    return value.strip()[:100] if isinstance(value, str) else ""


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def day_start(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def date_range(qs, params, field="created_at"):
    start, end = parse_date(get(params, "start")), parse_date(get(params, "end"))
    if start:
        qs = qs.filter(**{f"{field}__gte": day_start(start)})
    if end:
        qs = qs.filter(**{f"{field}__lt": day_start(end + timedelta(days=1))})
    return qs


def order_filter(qs, params):
    from apps.orders.models import Order
    term, status = get(params, "q"), get(params, "status")
    if term:
        qs = qs.filter(Q(number__icontains=term) | Q(phone__icontains=term) | Q(full_name__icontains=term)
                       | Q(email__icontains=term))
    if status in Order.Status.values:
        qs = qs.filter(status=status)
    elif status == "refund_due":
        qs = qs.filter(payment_status=Order.PaymentStatus.REFUND_DUE)
    elif status == "open":
        qs = qs.filter(status__in=["pending", "confirmed", "processing", "packed"])
    if (method := get(params, "method")) in Order.Method.values:
        qs = qs.filter(payment_method=method)
    if (paid := get(params, "paid")) in Order.PaymentStatus.values:
        qs = qs.filter(payment_status=paid)
    if district := get(params, "district"):
        qs = qs.filter(district=district)
    if coupon := get(params, "coupon"):
        qs = qs.filter(coupon_code__iexact=coupon)
    if customer := get(params, "customer"):
        qs = qs.filter(user_id=customer) if customer.isdecimal() else qs
    return date_range(qs, params)


def product_filter(qs, params):
    from apps.catalog.models import Product
    term, status = get(params, "q"), get(params, "status")
    if term:
        qs = qs.filter(Q(name__icontains=term) | Q(sku__icontains=term) | Q(barcode=term))
    if status in Product.Status.values:
        qs = qs.filter(status=status)
    if (category := get(params, "category")).isdecimal():
        qs = qs.filter(Q(category_id=category) | Q(category__parent_id=category))
    flag = get(params, "flag")
    if flag in ("is_featured", "is_new_arrival", "is_bestseller"):
        qs = qs.filter(**{flag: True})
    elif flag == "sale":
        qs = qs.filter(discount_price__isnull=False)
    elif flag == "no_cost":
        qs = qs.filter(cost_price__isnull=True)
    stock = get(params, "stock")
    if stock in ("out", "low", "in"):
        qs = qs.annotate(units=Sum("variants__inventory__quantity"))
        qs = {"out": qs.filter(Q(units=0) | Q(units__isnull=True)), "low": qs.filter(units__gt=0, units__lte=5),
              "in": qs.filter(units__gt=5)}[stock]
    return qs


def sorted_by(qs, params, allowed, default):
    """?sort=total or ?sort=-total, limited to `allowed` {name: field}."""
    key = get(params, "sort")
    name = key.lstrip("-")
    if name not in allowed:
        return qs.order_by(*default), default[0]
    field = allowed[name]
    return qs.order_by(F(field).desc(nulls_last=True) if key.startswith("-") else F(field).asc(nulls_last=True),
                       "-pk"), key


PAGE_SIZES = (25, 50, 100)


def paginate(qs, params, default=25):
    size = int(get(params, "size")) if get(params, "size").isdecimal() else default
    size = size if size in PAGE_SIZES else default
    paginator = Paginator(qs, size)
    return paginator.get_page(get(params, "page"))
