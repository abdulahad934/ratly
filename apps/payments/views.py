from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_GET, require_POST

from apps.core.ratelimit import client_ip, ratelimit
from apps.orders.models import Order
from apps.orders.services import OrderError

from .gateways import GatewayError, get_gateway
from .models import Payment
from .services import finalise, start_payment


@require_POST
@ratelimit("pay", 15, 600)
def pay(request, token):
    order = get_object_or_404(Order, token=token)
    if order.payment_method == Order.Method.COD:
        return redirect(order)
    try:
        return redirect(start_payment(order, client_ip(request)))
    except OrderError as exc:
        messages.error(request, str(exc))
        return redirect(order)


@require_GET
def callback(request, reference):
    """The customer returns here. The URL's own status is never trusted; we ask the gateway."""
    payment = get_object_or_404(Payment.objects.select_related("order"), reference=reference)
    if payment.gateway_id and payment.status != Payment.Status.SUCCESS:
        gateway = get_gateway(payment.provider)
        # Only capture money while the order still needs it (not cancelled or already paid).
        approved = (request.GET.get("status", "").lower() == "success"
                    and payment.order.status == Order.Status.AWAITING_PAYMENT)
        try:
            paid = finalise(payment, gateway.confirm(payment) if approved else gateway.query(payment))
        except GatewayError:
            messages.warning(request, "We are still checking your payment. Please refresh this page in a few "
                                      "minutes before paying again.")
            return redirect(payment.order)
        if paid:
            messages.success(request, "Thank you. Your payment was received.")
        else:
            messages.error(request, "The payment was not completed. You can try again below.")
    return redirect(payment.order)
