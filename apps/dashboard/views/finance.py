from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import OuterRef, Q, Subquery, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.couriers import gateways as courier_gateways
from apps.couriers.gateways import CourierError
from apps.couriers.models import CourierSettlement, Shipment
from apps.couriers.services import settle, unsettled
from apps.orders.models import Order, OrderEvent, Refund
from apps.orders.services import OrderError
from apps.payments.gateways import payment_methods
from apps.payments.models import Payment
from apps.payments.services import reconcile

from ..access import staff
from ..audit import audit
from ..common import badge, dates, link, money, page, records, search, select, tabs_for
from ..filters import date_range, get, parse_date


@staff("payments.view_payment")
def transactions(request):
    found = date_range(Payment.objects.select_related("order"), request.GET)
    term, status, provider = get(request.GET, "q"), get(request.GET, "status"), get(request.GET, "method")
    if term:
        found = found.filter(Q(order__number__icontains=term) | Q(transaction_id__icontains=term)
                             | Q(reference__icontains=term))
    if status in Payment.Status.values:
        found = found.filter(status=status)
    if provider in ("bkash", "nagad"):
        found = found.filter(provider=provider)
    can_verify = request.user.has_perm("orders.change_order")
    return records(
        request, active="transactions", title="Online payments",
        empty="No online payments yet. bKash and Nagad payments appear here once those methods are configured.", queryset=found,
        columns=[("Started", None, ""), ("Order", None, ""), ("Method", None, ""), ("Our reference", None, ""),
                 ("Transaction", None, ""), ("Result", None, ""), ("Amount", None, "r"), ("", None, "r")],
        row=lambda p: [p.created_at, link(p.order.number, reverse("dashboard:order", args=[p.order_id])),
                       p.get_provider_display(), p.reference, p.transaction_id or "-",
                       badge(p.status, p.get_status_display()), money(p.amount),
                       {"post": reverse("dashboard:payment_verify", args=[p.pk]), "label": "Check with gateway"}
                       if can_verify and p.status == Payment.Status.INITIATED and p.gateway_id else ""],
        filters=[search(term, "Order, transaction or reference"),
                 select("method", "Method", [("bkash", "bKash"), ("nagad", "Nagad")], provider),
                 select("status", "Result", Payment.Status.choices, status), *dates(request.GET)],
        intro="bKash and Nagad payments. A payment counts as successful only after the gateway itself confirms it. "
              "Cash on Delivery is collected by the courier: see Courier payments.")


@require_POST
@staff("orders.change_order")
def payment_verify(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("order"), pk=pk)
    try:
        reconcile(payment.order)
        payment.refresh_from_db()
        audit(request, "payment_check", f"Checked {payment} with the gateway: {payment.get_status_display()}",
              payment.order)
        messages.success(request, f"The gateway says: {payment.get_status_display()}.")
    except OrderError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:transactions")


@staff("orders.view_refund")
def refunds(request):
    """Returns in one place: orders that came back, refunds still to send, refunds sent."""
    back = Order.objects.filter(status=Order.Status.RETURNED)
    due = Order.objects.filter(payment_status=Order.PaymentStatus.REFUND_DUE)
    due_total = sum((o.total - o.refunded_amount for o in due.prefetch_related("refunds")), Decimal(0))
    sees_orders = request.user.has_perm("orders.view_order")
    show = request.GET.get("show", "") if sees_orders else "sent"
    tabs = tabs_for(request.GET, "show", [
        ("", "Returned orders", back.count()), ("due", "Refund due", due.count()),
        ("sent", "Refunds sent", Refund.objects.count())]) if sees_orders else []
    shared = {"active": "refunds", "title": "Returns and refunds", "tabs": tabs,
              "filters": [{"type": "hidden", "name": "show", "value": show}, *dates(request.GET)] if tabs
              else dates(request.GET),
              "intro": f"Still to refund: {due.count()} order(s), {due_total:,.2f} BDT. Open an order to check in returned "
                       "items and to record a refund after you have sent it."}
    if show == "sent":
        return records(
            request, queryset=date_range(Refund.objects.select_related("order", "created_by"), request.GET), **shared,
            columns=[("Sent", None, ""), ("Order", None, ""), ("Method", None, ""), ("Reference", None, ""),
                     ("Amount", None, "r"), ("By", None, "")],
            row=lambda r: [r.created_at, link(r.order.number, reverse("dashboard:order", args=[r.order_id]), panel=True)
                           if sees_orders else r.order.number,
                           r.get_method_display(), r.reference or "-", money(r.amount),
                           r.created_by.email if r.created_by else "-"],
            empty="No refunds have been sent yet.")
    note = OrderEvent.objects.filter(order=OuterRef("pk"), is_public=True).exclude(text="Refund completed")
    found = date_range((due if show == "due" else back).prefetch_related("refunds").annotate(
        last_note=Subquery(note.values("text")[:1]), last_at=Subquery(note.values("created_at")[:1])), request.GET)
    return records(
        request, queryset=found.order_by("-last_at", "-pk"), **shared,
        columns=[("Order", None, ""), ("Customer", None, ""), ("Status", None, ""), ("Reason or last note", None, ""),
                 ("Updated", None, ""), ("Payment", None, ""), ("Left to refund", None, "r")],
        row=lambda o: [link(o.number, reverse("dashboard:order", args=[o.pk]), panel=True), o.full_name,
                       badge(o.status, o.get_status_display()), o.last_note or "-", o.last_at or "-",
                       badge(o.payment_status, o.get_payment_status_display()),
                       money(o.total - o.refunded_amount) if o.payment_status == Order.PaymentStatus.REFUND_DUE else "-"],
        empty="No refunds to send." if show == "due" else
              "No returned orders. An order appears here when its status is set to Returned.")


@staff("couriers.view_couriersettlement")
def settlements(request):
    courier = get(request.GET, "courier")
    choices = [(c["code"], c["name"]) for c in courier_gateways.couriers()]
    waiting = []
    for code, name in choices:
        rows = unsettled(code)
        sums = rows.aggregate(cash=Sum("cod_amount"), charges=Sum("charge"))
        if rows.exists():
            waiting.append({"code": code, "name": name, "count": rows.count(), "cash": sums["cash"] or 0,
                            "charges": sums["charges"] or 0, "due": (sums["cash"] or 0) - (sums["charges"] or 0)})
    open_list = list(unsettled(courier)[:300]) if courier in dict(choices) else []
    found = CourierSettlement.objects.all()
    return page(request, "dashboard/settlements.html", "settlements", "Courier payments", {
        "waiting": waiting, "courier": courier, "courier_name": dict(choices).get(courier, ""),
        "open_list": open_list, "settlements": [(s, s.figures()) for s in found[:50]],
        "can_settle": request.user.has_perm("couriers.add_couriersettlement"),
        "today": timezone.localdate()}, [("Courier payments", None)])


@require_POST
@staff("couriers.add_couriersettlement")
def settlement_new(request):
    courier = request.POST.get("courier", "")
    try:
        amount = Decimal(request.POST.get("amount", "")).quantize(Decimal("0.01"))
        received = parse_date(request.POST.get("received_on", "")) or timezone.localdate()
        if amount < 0:
            raise InvalidOperation
        settlement = settle(courier, [i for i in request.POST.getlist("shipments") if i.isdecimal()], amount, received,
                            request.POST.get("reference", ""), request.POST.get("note", ""), request.user)
        figures = settlement.figures()
        audit(request, "settlement", f"Courier payment {amount} BDT from {settlement.get_courier_display()}",
              changes={"expected": ("", str(figures["expected"])), "received": ("", str(amount))})
        if figures["difference"]:
            messages.warning(request, f"Recorded, but the payment differs from what was expected by "
                                      f"{figures['difference']:,.2f} BDT. Check with the courier.")
        else:
            messages.success(request, "Courier payment recorded. It matches the parcels exactly.")
    except InvalidOperation:
        messages.error(request, "Enter the amount you received.")
    except CourierError as exc:
        messages.error(request, str(exc))
    return redirect(reverse("dashboard:settlements") + f"?courier={courier}")


@staff("payments.view_payment")
def payment_setup(request):
    return page(request, "dashboard/payments.html", "payments", "Payment methods", {"methods": payment_methods()},
                [("Payment methods", None)])


@staff("dashboard.manage_couriers")
def courier_setup(request):
    return page(request, "dashboard/couriers.html", "couriers", "Couriers", {
        "couriers": courier_gateways.couriers(),
        "open": Shipment.objects.filter(status__in=["booked", "in_transit", "returning"]).count()},
        [("Couriers", None)])
