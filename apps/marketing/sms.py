"""Text messages (orders, and sign-in codes from apps/accounts/phone.py) through a Bangladeshi SMS gateway (BulkSMSBD-style HTTP API).

Switched off until SMS_API_KEY and SMS_SENDER_ID are in .env. Messages are queued and sent by the background
worker, so a slow gateway never delays a customer's checkout.
"""
import logging

import requests
from django.conf import settings

from apps.core.site import site

from .models import SmsMessage

log = logging.getLogger(__name__)

TEXTS = {
    "placed": "{brand}: thank you! Order {number} is received. Total {total} BDT. We will call to confirm.",
    "shipped": "{brand}: order {number} is on its way.{tracking}",
    "delivered": "{brand}: order {number} was delivered. Thank you for shopping with us!",
}


def is_configured():
    return bool(settings.SMS["api_key"] and settings.SMS["sender_id"])


def queue_order_sms(order, event):
    if not site()["SMS"].get(event) or not order.phone:
        return None
    shipment = order.shipments.first() if event == "shipped" else None
    tracking = f" Tracking: {shipment.tracking_code}" if shipment and shipment.tracking_code else ""
    text = TEXTS[event].format(brand=site()["BRAND"]["name"], number=order.number, total=f"{order.total:,.0f}",
                               tracking=tracking)
    message = SmsMessage.objects.create(order=order, phone=order.phone, text=text[:480])
    from apps.dashboard.jobs import enqueue
    enqueue("send_sms", {"id": message.pk})
    return message


def deliver(phone, text, timeout=20):
    """Hand one text to the gateway. Returns (accepted, the gateway's answer). The text itself is never logged."""
    if not is_configured():
        return False, "SMS_API_KEY or SMS_SENDER_ID missing"
    try:
        response = requests.post(settings.SMS["api_url"], timeout=timeout, data={
            "api_key": settings.SMS["api_key"], "senderid": settings.SMS["sender_id"],
            "number": "88" + phone, "message": text, "type": "text"})
        data = response.json()
        ok = response.ok and str(data.get("response_code")) == "202"
        answer = str(data.get("success_message") or data.get("error_message") or data)[:250]
    except (requests.RequestException, ValueError, AttributeError) as exc:
        ok, answer = False, exc.__class__.__name__
    if not ok:
        log.warning("SMS to ...%s failed: %s", phone[-3:], answer)
    return ok, answer


def send(message):
    if not is_configured():
        message.status, message.response = SmsMessage.Status.SKIPPED, "SMS_API_KEY or SMS_SENDER_ID missing"
        message.save(update_fields=["status", "response"])
        return False
    ok, message.response = deliver(message.phone, message.text)
    message.status = SmsMessage.Status.SENT if ok else SmsMessage.Status.FAILED
    message.save(update_fields=["status", "response"])
    return ok
