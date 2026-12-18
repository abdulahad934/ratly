from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.accounts.models import ShippingAddress
from apps.cart.services import cart_items, get_cart, moq_problem
from apps.core.ratelimit import client_ip, ratelimit
from apps.marketing.middleware import campaign_from
from apps.payments.gateways import payment_methods
from apps.payments.services import reconcile, start_payment

from .forms import CheckoutForm, TrackForm
from .models import Order
from .services import OrderError, change_status, delivery_charge, place_order, totals

ADDRESS_FIELDS = ["full_name", "phone", "address", "area", "district", "postcode"]


@never_cache
@ratelimit("checkout", 20, 600)
def checkout(request):
    cart = get_cart(request)
    items = cart_items(cart)
    if not items:
        messages.info(request, "Your bag is empty.")
        return redirect("cart:detail")
    if problem := moq_problem(items):
        messages.error(request, problem)
        return redirect("cart:detail")
    code = request.session.get("coupon", "")
    user = request.user
    addresses = list(user.addresses.all()) if user.is_authenticated else []

    if request.method == "POST":
        form = CheckoutForm(request.POST)
        if form.is_valid():
            details = form.order_details()
            details["utm_source"], details["utm_campaign"] = campaign_from(request)
            try:
                order = place_order(cart, details, code, user, form.cleaned_data["expected_goods"])
            except OrderError as exc:
                messages.error(request, str(exc))
                # A coupon that no longer applies is removed so the customer can continue.
                if code and totals(items, code, details["district"], user, details["phone"])["coupon_problem"]:
                    request.session.pop("coupon", None)
                    messages.info(request, "The coupon was removed. Please check the new total.")
                return redirect("orders:checkout" if cart_items(cart) else "cart:detail")
            request.session.pop("coupon", None)
            if user.is_authenticated and form.cleaned_data["save_address"]:
                address = {k: details[k] for k in ADDRESS_FIELDS}
                if not user.addresses.filter(**address).exists():
                    ShippingAddress.objects.create(user=user, is_default=not addresses, **address)
            if order.payment_method != Order.Method.COD:
                try:
                    return redirect(start_payment(order, client_ip(request)))
                except OrderError as exc:
                    messages.error(request, str(exc))
            return redirect(order)
    else:
        initial = {"payment_method": "cod"}
        if user.is_authenticated:
            initial |= {"email": user.email, "full_name": user.get_full_name()}
            chosen = next((a for a in addresses if str(a.pk) == request.GET.get("address")),
                          addresses[0] if addresses else None)
            if chosen:
                initial |= {k: getattr(chosen, k) for k in ADDRESS_FIELDS}
            elif hasattr(user, "profile"):
                initial["phone"] = user.profile.phone
        form = CheckoutForm(initial=initial)

    prices = totals(items, code, form["district"].value() or "Dhaka", user)
    if prices["coupon_problem"]:
        request.session.pop("coupon", None)
        messages.info(request, f"Coupon removed: {prices['coupon_problem']}")
        prices = totals(items, "", form["district"].value() or "Dhaka", user)
    return render(request, "orders/checkout.html", {
        "form": form, "items": items, "prices": prices, "addresses": addresses, "methods": payment_methods(),
        "dhaka_charge": delivery_charge("Dhaka", prices["goods"]),
        "outside_charge": delivery_charge("", prices["goods"]),
    })


def get_order(token):
    return get_object_or_404(Order.objects.prefetch_related("items__product__images", "events"), token=token)


@never_cache
def detail(request, token):
    """Reached by an unguessable link, so guests can see their own order."""
    order = get_order(token)
    if order.user_id and order.user != request.user and not request.user.is_staff:
        if request.user.is_authenticated:
            raise Http404
        return redirect(f"/account/login/?next={request.path}")
    response = render(request, "orders/detail.html", {
        "order": order, "events": [e for e in order.events.all() if e.is_public]})
    response["X-Robots-Tag"] = "noindex"
    response["Referrer-Policy"] = "same-origin"
    return response


@require_POST
def cancel(request, token):
    order = get_order(token)
    if order.user_id and order.user != request.user:
        raise Http404
    try:
        if not order.customer_can_cancel:
            raise OrderError("This order can no longer be cancelled online. Please contact us.")
        reconcile(order)  # a finished payment stops the cancellation
        change_status(order, Order.Status.CANCELLED, request.user, "Cancelled by customer")
        messages.success(request, "Your order has been cancelled.")
    except OrderError as exc:
        messages.error(request, str(exc))
    return redirect(order)


@never_cache
@ratelimit("track", 15, 600)
def track(request):
    """Shows progress only, never the address, because it needs no sign-in."""
    form = TrackForm(request.POST or None)
    order = None
    if request.method == "POST" and form.is_valid():
        order = Order.objects.filter(**form.cleaned_data).first()
        if order is None:
            form.add_error(None, "We could not find an order with that number and mobile number.")
    return render(request, "orders/track.html", {
        "form": form, "order": order, "events": order.events.filter(is_public=True) if order else []})
