"""All rules for pricing, placing and changing orders live here."""
import logging
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Sum
from django.template.loader import render_to_string
from django.utils import timezone

from apps.cart.models import Cart
from apps.cart.services import cart_items, is_sellable, moq_problem
from apps.stock import services as stock
from apps.core.site import site

from .models import Coupon, Order, OrderEvent, OrderItem, Refund

log = logging.getLogger(__name__)


class OrderError(Exception):
    """A problem that can be shown to the customer or staff member."""


def delivery_charge(district, amount):
    rules = site()["DELIVERY"]
    if rules["free_over"] and amount >= rules["free_over"]:
        return Decimal(0)
    return Decimal(rules["inside_dhaka"] if district == "Dhaka" else rules["outside_dhaka"])


def totals(items, coupon_code="", district="Dhaka", user=None, phone=""):
    """Price a list of cart items. The server is always the source of truth."""
    subtotal = sum((i.line_total for i in items), Decimal(0))
    coupon = Coupon.objects.filter(code=coupon_code.upper()).first() if coupon_code else None
    problem = ""
    if coupon_code:
        problem = coupon.problem(subtotal, user, phone) if coupon else "This coupon code is not valid."
        if problem:
            coupon = None
    discount = coupon.discount_for(subtotal) if coupon else Decimal(0)
    goods = subtotal - discount
    delivery = delivery_charge(district, goods) if items else Decimal(0)
    return {
        "subtotal": subtotal, "coupon": coupon, "coupon_problem": problem, "discount": discount,
        "goods": goods, "delivery": delivery, "total": goods + delivery,
        "free_delivery_gap": max(Decimal(site()["DELIVERY"]["free_over"]) - goods, Decimal(0)),
    }


@transaction.atomic
def place_order(cart, details, coupon_code, user, expected_goods):
    """Turn a cart into an order, reserving stock. Raises OrderError if anything changed."""
    cart = Cart.objects.select_for_update().filter(pk=cart.pk).first() if cart else None
    items = cart_items(cart)
    if not items:
        raise OrderError("Your bag is empty.")
    if coupon_code:  # lock so usage limits hold under simultaneous checkouts
        Coupon.objects.select_for_update().filter(code=coupon_code.upper()).first()
    prices = totals(items, coupon_code, details["district"], user, details["phone"])
    if prices["coupon_problem"]:
        raise OrderError(prices["coupon_problem"])
    if prices["goods"] != expected_goods:
        raise OrderError("Prices in your bag have changed. Please review the new total and try again.")

    for item in items:
        if not is_sellable(item.variant):
            raise OrderError(f"{item.variant} is no longer available. Please update your bag.")
    if problem := moq_problem(items):
        raise OrderError(problem)
    if details["payment_method"] == Order.Method.COD and cod_blocked(user, details["phone"]):
        raise OrderError("Cash on Delivery is not available for this account. Please choose bKash or Nagad.")

    online = details["payment_method"] != Order.Method.COD
    order = Order.objects.create(
        **details, user=user if user.is_authenticated else None,
        status=Order.Status.AWAITING_PAYMENT if online else Order.Status.PENDING,
        subtotal=prices["subtotal"], discount=prices["discount"], delivery_charge=prices["delivery"],
        total=prices["total"], coupon=prices["coupon"],
        coupon_code=prices["coupon"].code if prices["coupon"] else "",
    )
    short = stock.reserve_for_order(order, items)  # locks each stock row; rolls everything back if short
    if short:
        raise OrderError(f"{short.variant} is no longer available in the quantity you chose. "
                         "Please update your bag.")
    OrderItem.objects.bulk_create([OrderItem(
        order=order, product=i.variant.product, variant=i.variant, name=i.variant.product.name,
        sku=i.variant.sku, options=i.variant.label, unit_price=i.unit_price,
        unit_cost=i.variant.product.cost_price, quantity=i.quantity) for i in items])
    if prices["coupon"]:
        Coupon.objects.filter(pk=prices["coupon"].pk).update(used_count=F("used_count") + 1)
    add_event(order, "Order received, waiting for payment" if online else "Order placed")
    cart.items.all().delete()
    if not online:
        transaction.on_commit(lambda: send_confirmation(order))
        transaction.on_commit(lambda: notify_by_sms(order, "placed"))
    return order


def cod_blocked(user, phone):
    from apps.accounts.models import CustomerProfile
    if user is not None and user.is_authenticated and CustomerProfile.objects.filter(user=user, cod_blocked=True).exists():
        return True
    return bool(phone) and CustomerProfile.objects.filter(phone=phone, cod_blocked=True).exists()


def add_event(order, text, user=None, public=True):
    OrderEvent.objects.create(order=order, text=text, is_public=public,
                              created_by=user if user and user.is_authenticated else None)


def restock(order, user=None):
    stock.release_order(order, user)


@transaction.atomic
def change_status(order, new_status, user=None, text=""):
    """Move an order along its workflow, keeping stock, coupon and payment in step."""
    seen_status = order.status
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status != seen_status:  # for example, a payment was confirmed a moment ago
        raise OrderError(f"This order has just changed to “{order.get_status_display()}”. Please check it again.")
    if new_status not in Order.TRANSITIONS[order.status]:
        raise OrderError(f"An order that is “{order.get_status_display()}” cannot be changed that way.")
    order.status = new_status
    if new_status == Order.Status.CANCELLED:
        restock(order, user)
        if order.coupon_id:
            Coupon.objects.filter(pk=order.coupon_id, used_count__gt=0).update(used_count=F("used_count") - 1)
    if new_status in (Order.Status.CANCELLED, Order.Status.RETURNED):
        if order.payment_status == Order.PaymentStatus.PAID:
            order.payment_status = Order.PaymentStatus.REFUND_DUE
    if (new_status == Order.Status.DELIVERED and order.payment_method == Order.Method.COD
            and order.payment_status == Order.PaymentStatus.UNPAID):
        mark_paid(order)
        add_event(order, "Cash collected on delivery", user, public=False)
    order.save()
    add_event(order, text or order.get_status_display(), user)
    if new_status in (Order.Status.SHIPPED, Order.Status.DELIVERED):
        transaction.on_commit(lambda: notify_by_sms(order, new_status))
    return order


def mark_paid(order):
    order.payment_status = Order.PaymentStatus.PAID
    order.paid_at = timezone.now()


@transaction.atomic
def record_refund(order, amount, method, user, reference="", note=""):
    """Record money staff have already sent back. When the full amount is back, the order is Refunded."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.payment_status != Order.PaymentStatus.REFUND_DUE:
        raise OrderError("This order has no refund due.")
    already = order.refunds.aggregate(t=Sum("amount"))["t"] or Decimal(0)
    if amount <= 0 or already + amount > order.total:
        raise OrderError(f"The refund can be at most {order.total - already:,.2f} BDT.")
    refund = Refund.objects.create(order=order, amount=amount, method=method, reference=reference[:80],
                                   note=note[:250], created_by=user if user and user.is_authenticated else None)
    if already + amount == order.total:
        order.payment_status = Order.PaymentStatus.REFUNDED
        if order.status in (Order.Status.CANCELLED, Order.Status.RETURNED):
            order.status = Order.Status.REFUNDED
        order.save(update_fields=["payment_status", "status", "updated_at"])
        add_event(order, "Refund completed", user)
    else:
        add_event(order, f"Part refund of {amount:,.2f} BDT sent", user, public=False)
    return refund


def mark_refunded(order, user):
    """Refund whatever is still owed in one go."""
    already = order.refunds.aggregate(t=Sum("amount"))["t"] or Decimal(0)
    return record_refund(order, order.total - already, Refund.Method.CASH, user, note="Marked as refunded")


EDITABLE_FIELDS = ["full_name", "phone", "email", "address", "area", "district", "postcode", "note", "delivery_charge"]


@transaction.atomic
def edit_order(order, changes, user):
    """Correct customer or delivery details before the parcel leaves. Returns {field: (old, new)}."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if not order.is_editable:
        raise OrderError("This order has already left the warehouse, so its details cannot be changed.")
    if "delivery_charge" in changes and order.payment_status != Order.PaymentStatus.UNPAID:
        if changes["delivery_charge"] != order.delivery_charge:
            raise OrderError("The delivery charge of a paid order cannot be changed.")
    diff = {}
    for field in EDITABLE_FIELDS:
        if field in changes and changes[field] != getattr(order, field):
            diff[field] = (getattr(order, field), changes[field])
            setattr(order, field, changes[field])
    if not diff:
        return diff
    if "delivery_charge" in diff:
        order.total = order.subtotal - order.discount + order.delivery_charge
    order.save()
    labels = {f: Order._meta.get_field(f).verbose_name for f in diff}
    add_event(order, "Details changed: " + ", ".join(labels.values()), user, public=False)
    return {f: (str(a), str(b)) for f, (a, b) in diff.items()}


def notify_by_sms(order, event):
    """Queue a text message if the owner switched this event on and an SMS account is set up."""
    try:
        from apps.marketing.sms import queue_order_sms
        queue_order_sms(order, event)
    except Exception:  # a text message must never break an order
        log.exception("Could not queue SMS for order %s", order.number)


def send_confirmation(order):
    if not order.email:
        return
    try:
        brand = site()["BRAND"]
        body = render_to_string("emails/order_confirmation.txt", {
            "order": order, "BRAND": brand, "SITE_URL": settings.SITE_URL})
        send_mail(f"{brand['name']}: order {order.number}", body, None, [order.email])
    except Exception:  # an email failure must never break a completed order
        log.exception("Could not send confirmation for order %s", order.number)
