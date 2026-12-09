import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.orders.models import Order
from apps.orders.services import OrderError, add_event, mark_paid, send_confirmation

from .gateways import GatewayError, get_gateway
from .models import Payment

log = logging.getLogger(__name__)


def start_payment(order, ip):
    """Create a payment attempt and return the gateway page to send the customer to."""
    gateway = get_gateway(order.payment_method)
    if not gateway.is_configured:
        raise OrderError("This payment method is not available right now.")
    reconcile(order)  # the customer may already have paid in another tab
    order.refresh_from_db()
    if order.status != Order.Status.AWAITING_PAYMENT:
        raise OrderError("This order is no longer waiting for payment.")
    payment = Payment.objects.create(order=order, provider=gateway.code, amount=order.total)
    callback = settings.SITE_URL + reverse("payments:callback", args=[payment.reference])
    try:
        payment.gateway_id, url = gateway.create(payment, callback, ip)
    except GatewayError as exc:
        payment.status, payment.message = Payment.Status.FAILED, str(exc)[:250]
        payment.save()
        log.warning("%s could not start: %s", payment, exc)
        raise OrderError("We could not connect to the payment service. Please try again.") from exc
    payment.save()
    return url


def reconcile(order):
    """Ask the gateway about unfinished attempts. Raises OrderError if it cannot answer.

    Attempts older than three days are skipped so a gateway that has forgotten them cannot block an order.
    """
    recent = timezone.now() - timedelta(days=3)
    for payment in order.payments.filter(
            status=Payment.Status.INITIATED, created_at__gt=recent).exclude(gateway_id=""):
        try:
            finalise(payment, get_gateway(payment.provider).query(payment))
        except GatewayError as exc:
            raise OrderError("We could not check your earlier payment. Please try again shortly.") from exc


@transaction.atomic
def finalise(payment, result, close=False):
    """Apply a gateway answer. Safe to call repeatedly. Returns True once paid.

    close=True records an unpaid answer as "not completed"; otherwise the attempt stays open.
    """
    order = Order.objects.select_for_update().get(pk=payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == Payment.Status.SUCCESS:
        return True
    if not result.paid:
        payment.message = result.message[:250]
        if close:
            payment.status = Payment.Status.FAILED
        payment.save()
        return False
    if result.amount != payment.amount or result.reference != payment.reference:
        log.error("Payment mismatch for %s: %s", payment, result)
        payment.status, payment.message = Payment.Status.FAILED, "Amount or reference did not match"
        payment.save()
        add_event(order, f"{payment} did not match this order. Check the merchant portal.", public=False)
        return False

    payment.status = Payment.Status.SUCCESS
    payment.transaction_id, payment.message = result.transaction_id, ""
    payment.save()
    already_paid = order.payment_status == Order.PaymentStatus.PAID
    if order.status == Order.Status.AWAITING_PAYMENT:
        mark_paid(order)
        order.status = Order.Status.CONFIRMED
        order.save()
        add_event(order, f"Payment received with {payment.get_provider_display()}")
        transaction.on_commit(lambda: send_confirmation(order))
    elif already_paid:
        add_event(order, f"Second payment received ({payment.transaction_id}). Refund it.", public=False)
    else:  # money arrived after the order was cancelled
        mark_paid(order)
        order.payment_status = Order.PaymentStatus.REFUND_DUE
        order.save()
        add_event(order, "Payment arrived after cancellation. A refund is due.")
    return True
