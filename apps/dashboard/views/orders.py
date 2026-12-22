from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Prefetch
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import DISTRICT_CHOICES, normalise_phone
from apps.couriers import gateways as courier_gateways
from apps.couriers.gateways import CourierError
from apps.couriers.models import Shipment
from apps.couriers.services import BOOKABLE, amount_to_collect, book
from apps.orders.models import Order, OrderItem, Refund
from apps.orders.services import OrderError, add_event, change_status, edit_order, record_refund
from apps.payments.services import reconcile
from apps.stock.models import Warehouse
from apps.stock.services import StockError, default_warehouse, receive_return

from ..access import staff
from ..audit import audit
from ..barcode import code128_svg
from ..common import page, tabs_for
from ..exports import respond
from ..filters import get, order_filter, paginate, sorted_by
from .requests import messages_url

SORTS = {"date": "created_at", "total": "total", "status": "status", "customer": "full_name"}


@staff("orders.view_order")
def orders(request):
    found, sort = sorted_by(order_filter(Order.objects.all(), request.GET), request.GET, SORTS,
                            ["-created_at", "-id"])
    found = found.only("pk", "number", "full_name", "phone", "district", "created_at", "status", "total",
                       "payment_method", "payment_status")
    if fmt := get(request.GET, "export"):
        if not request.user.has_perms(["dashboard.export_data", "dashboard.export_customers"]):
            raise PermissionDenied
        response = respond(request, "dataset", "orders", request.GET.dict(), fmt)
        if response is None:
            messages.info(request, "The file is large, so it is being prepared. It will appear under Downloads.")
            return redirect("dashboard:downloads")
        return response
    statuses = [("open", "To ship"), *[(s, l) for s, l in Order.Status.choices], ("refund_due", "Refund due")]
    per_status = dict(Order.objects.order_by().values_list("status").annotate(n=Count("pk")))
    due = Order.objects.filter(payment_status=Order.PaymentStatus.REFUND_DUE).count()
    counts = {**per_status, "": sum(per_status.values()), "refund_due": due,
              "open": sum(per_status.get(s, 0) for s in ("pending", "confirmed", "processing", "packed"))}
    tabs = tabs_for(request.GET, "status", [(key, label, counts.get(key, 0)) for key, label in (
        ("", "All"), ("pending", "New"), ("open", "To ship"), ("shipped", "Shipped"), ("delivered", "Delivered"),
        ("cancelled", "Cancelled"), ("returned", "Returned"), ("refund_due", "Refund due"))])
    return page(request, "dashboard/orders.html", "orders", "Orders", {
        "tabs": tabs,
        "page": paginate(found, request.GET), "sort": sort, "statuses": statuses,
        "methods": Order.Method.choices, "districts": [d for d, _ in DISTRICT_CHOICES],
        "bulk": [("confirmed", "Mark confirmed"), ("processing", "Mark being prepared"), ("packed", "Mark packed"),
                 ("shipped", "Mark shipped"), ("delivered", "Mark delivered")],
        "can_export": request.user.has_perms(["dashboard.export_data", "dashboard.export_customers"]),
        "params": request.GET}, [("Orders", None)])


@require_POST
@staff("orders.change_order")
def orders_bulk(request):
    ids = [i for i in request.POST.getlist("ids") if i.isdecimal()][:200]
    target = request.POST.get("status", "")
    if target not in Order.Status.values or target in ("cancelled", "returned", "refunded"):
        messages.error(request, "Choose what to do with the selected orders.")
        return redirect(request.POST.get("next") or "dashboard:orders")
    done, problems = 0, []
    for order in Order.objects.filter(pk__in=ids).order_by("pk"):
        try:
            change_status(order, target, request.user)
            done += 1
        except OrderError as exc:
            problems.append(f"{order.number}: {exc}")
    if done:
        audit(request, "orders_bulk", f"Changed {done} order(s) to {Order.Status(target).label}")
        messages.success(request, f"{done} order{'' if done == 1 else 's'} updated.")
    for problem in problems[:5]:
        messages.error(request, problem)
    if len(problems) > 5:
        messages.error(request, f"{len(problems) - 5} more could not be changed.")
    return redirect(safe_next(request) or "dashboard:orders")


def safe_next(request):
    target = request.POST.get("next", "")
    return target if target.startswith("/dashboard/") and not target.startswith("//") else ""


@staff("orders.view_order")
def order_detail(request, pk):
    order = get_object_or_404(Order.objects.select_related("user", "coupon").prefetch_related(
        "items__variant", "events__created_by", "payments", "refunds__created_by",
        Prefetch("shipments", Shipment.objects.select_related("booked_by"))), pk=pk)
    user = request.user
    context = {
        "order": order, "items": list(order.items.all()), "events": list(order.events.all()),
        "refund_methods": Refund.Method.choices, "owed": order.total - order.refunded_amount,
        "couriers": courier_gateways.couriers() if order.status in BOOKABLE else [],
        "cod": amount_to_collect(order), "warehouses": Warehouse.objects.filter(is_active=True),
        "returnable": order.status in ("returned", "refunded", "delivered", "shipped"),
        "can_change": user.has_perm("orders.change_order"),
        "can_ship": user.has_perm("dashboard.manage_couriers"),
        "can_refund": user.has_perm("orders.add_refund"),
        "can_return": user.has_perm("stock.add_stockmovement"),
        "show_costs": user.has_perm("dashboard.view_finance"),
    }
    context["messages_url"] = messages_url(request, order.user) if order.user else ""
    if context["show_costs"]:
        cost = sum((i.unit_cost * i.quantity for i in context["items"] if i.unit_cost is not None), Decimal(0))
        context["cost"] = cost
        context["margin"] = order.subtotal - order.discount - cost
    return page(request, "dashboard/order_detail.html", "orders", order.number, context,
                [("Orders", reverse("dashboard:orders")), (order.number, None)])


@require_POST
@staff("orders.change_order")
def order_update(request, pk):
    order = get_object_or_404(Order, pk=pk)
    # What the staff member saw, so two people cannot update the same order by accident.
    if request.POST.get("seen_status") in Order.Status.values:
        order.status = request.POST["seen_status"]
    try:
        if note := request.POST.get("note", "").strip():
            add_event(order, note[:250], request.user, public=False)
            audit(request, "order_note", f"Note on {order.number}", order)
        if new := request.POST.get("status"):
            reconcile(order)
            before = order.status
            change_status(order, new, request.user)
            audit(request, "order_status", f"{order.number}: {Order.Status(before).label} to {Order.Status(new).label}",
                  order, {"status": (before, new)})
        if "refunded" in request.POST:
            if not request.user.has_perm("orders.add_refund"):
                raise PermissionDenied
            from apps.orders.services import mark_refunded
            mark_refunded(order, request.user)
            audit(request, "refund", f"Marked {order.number} refunded", order)
        messages.success(request, "Order updated.")
    except OrderError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:order", pk)


class OrderEditForm(forms.ModelForm):
    district = forms.ChoiceField(choices=DISTRICT_CHOICES)

    class Meta:
        model = Order
        fields = ["full_name", "phone", "email", "address", "area", "district", "postcode", "note", "delivery_charge"]

    def clean_phone(self):
        return normalise_phone(self.cleaned_data["phone"])


@staff("orders.change_order")
def order_edit(request, pk):
    order = get_object_or_404(Order, pk=pk)
    form = OrderEditForm(request.POST or None, instance=Order.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        try:
            changes = edit_order(order, {f: form.cleaned_data[f] for f in OrderEditForm.Meta.fields}, request.user)
            if changes:
                audit(request, "order_edit", f"Edited {order.number}", order, changes)
                messages.success(request, "Order details saved.")
            return redirect("dashboard:order", pk)
        except OrderError as exc:
            messages.error(request, str(exc))
    return page(request, "dashboard/form.html", "orders", f"Edit {order.number}", {
        "form": form, "cancel": reverse("dashboard:order", args=[pk]), "submit": "Save details",
        "intro": "Correct the customer's details before the parcel leaves. Every change is saved in the order history."
                 + ("" if order.is_editable else " This order has left the warehouse and can no longer be edited.")},
        [("Orders", reverse("dashboard:orders")), (order.number, reverse("dashboard:order", args=[pk])), ("Edit", None)])


@require_POST
@staff("orders.add_refund")
def order_refund(request, pk):
    order = get_object_or_404(Order, pk=pk)
    try:
        amount = Decimal(request.POST.get("amount", "")).quantize(Decimal("0.01"))
    except InvalidOperation:
        messages.error(request, "Enter the amount you sent back.")
        return redirect("dashboard:order", pk)
    method = request.POST.get("method", "")
    if method not in Refund.Method.values:
        messages.error(request, "Choose how the refund was sent.")
        return redirect("dashboard:order", pk)
    try:
        refund = record_refund(order, amount, method, request.user, request.POST.get("reference", ""),
                               request.POST.get("refund_note", ""))
        audit(request, "refund", f"Refund of {refund.amount} BDT for {order.number}", order,
              {"refund": ("", f"{refund.amount} by {refund.get_method_display()} {refund.reference}")})
        messages.success(request, "Refund recorded.")
    except OrderError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:order", pk)


@require_POST
@staff("orders.change_order", "stock.add_stockmovement")
def order_return(request, pk):
    order = get_object_or_404(Order, pk=pk)
    warehouse = Warehouse.objects.filter(pk=request.POST.get("warehouse", ""), is_active=True).first() \
        or default_warehouse()
    quantities = {}
    for item in OrderItem.objects.filter(order=order):
        good, bad = request.POST.get(f"good-{item.pk}", "0"), request.POST.get(f"bad-{item.pk}", "0")
        if not (good.isdecimal() and bad.isdecimal()):
            messages.error(request, "Enter whole numbers.")
            return redirect("dashboard:order", pk)
        quantities[item.pk] = (int(good), int(bad))
    try:
        received = receive_return(order, quantities, warehouse, request.user)
        add_event(order, f"{received} returned item(s) checked in at {warehouse}", request.user, public=False)
        audit(request, "return", f"Received {received} returned item(s) for {order.number}", order)
        messages.success(request, "Returned items recorded.")
    except StockError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:order", pk)


@require_POST
@staff("orders.change_order", "dashboard.manage_couriers")
def order_ship(request, pk):
    order = get_object_or_404(Order.objects.prefetch_related("items"), pk=pk)
    courier = request.POST.get("courier", "")
    if courier not in courier_gateways.GATEWAYS:
        messages.error(request, "Choose a courier.")
        return redirect("dashboard:order", pk)
    options = {k: request.POST.get(k, "").strip()[:100] for k in
               ("note", "weight", "city", "zone", "area", "area_id", "area_name", "tracking_code", "charge")}
    for key in ("city", "zone", "area", "area_id"):
        if options[key] and not options[key].isdecimal():
            options[key] = ""
    try:
        shipment = book(order, courier, options, request.user, mark_shipped=bool(request.POST.get("mark_shipped")))
        audit(request, "courier_booking", f"Booked {order.number} with {shipment.get_courier_display()}", order,
              {"tracking": ("", shipment.tracking_code or shipment.consignment_id)})
        messages.success(request, f"Booked with {shipment.get_courier_display()}.")
    except (CourierError, OrderError) as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:order", pk)


@staff("orders.view_order")
def order_print(request):
    """Invoices or shipping labels for one or more orders, ready to print."""
    kind = request.GET.get("kind", "invoice")
    ids = [i for i in request.GET.get("ids", "").split(",") if i.isdecimal()][:100]
    if kind not in ("invoice", "label") or not ids:
        return HttpResponseBadRequest("Choose orders to print.")
    found = Order.objects.filter(pk__in=ids).prefetch_related("items", "shipments").order_by("pk")
    for o in found:
        o.barcode = code128_svg(o.number, height=48 if kind == "label" else 40)
        o.shipment = next(iter(o.shipments.all()), None)
        o.cod = amount_to_collect(o)
    audit(request, "print", f"Printed {kind}s for {len(found)} order(s)")
    return render(request, "dashboard/print.html", {"orders": found, "kind": kind, "now": timezone.now()})


@staff("couriers.view_shipment")
def shipments(request):
    from ..common import badge, link, money, records, search, select
    found = Shipment.objects.select_related("order").order_by("-booked_at")
    status, courier, term = get(request.GET, "status"), get(request.GET, "courier"), get(request.GET, "q")
    if status in Shipment.Status.values:
        found = found.filter(status=status)
    if courier in courier_gateways.GATEWAYS:
        found = found.filter(courier=courier)
    if term:
        found = found.filter(order__number__icontains=term) | found.filter(tracking_code__icontains=term)
    return records(
        request, active="shipments", title="Shipments",
        empty="No parcels yet. Book a courier from an order that is confirmed or packed.", queryset=found,
        columns=[("Order", None, ""), ("Courier", None, ""), ("Tracking", None, ""), ("Status", None, ""),
                 ("At the courier", None, ""), ("Cash to collect", None, "r"), ("Charge", None, "r"),
                 ("Booked", None, "")],
        row=lambda s: [link(s.order.number, reverse("dashboard:order", args=[s.order_id])), s.get_courier_display(),
                       link(s.tracking_code, s.tracking_url) if s.tracking_url else s.tracking_code or "-",
                       badge(s.status, s.get_status_display()), s.courier_status or "-", money(s.cod_amount),
                       money(s.charge), s.booked_at],
        filters=[search(term, "Order or tracking code"),
                 select("courier", "Courier", [(c["code"], c["name"]) for c in courier_gateways.couriers()], courier),
                 select("status", "Status", Shipment.Status.choices, status)],
        actions=[{"label": "Check couriers now", "post": reverse("dashboard:shipments_sync"), "icon": "refresh-cw"}]
        if request.user.has_perm("dashboard.manage_couriers") else [],
        intro="Parcels are checked with Steadfast, Pathao and RedX every 30 minutes. Delivered parcels move their "
              "order to Delivered automatically.")


@require_POST
@staff("dashboard.manage_couriers")
def shipments_sync(request):
    from apps.couriers.services import sync_open
    result = sync_open(limit=100)
    audit(request, "courier_sync", f"Checked couriers: {result}")
    messages.success(request, result.capitalize() + ".")
    return redirect("dashboard:shipments")
