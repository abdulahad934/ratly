"""Official bKash and Nagad merchant API clients.

No gateway ever reports success by itself: every result below comes from a
server-to-server call, and services.finalise() checks amount and reference.
"""
import base64
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.crypto import get_random_string

TIMEOUT = 30


class GatewayError(Exception):
    """The gateway could not be reached or gave an unusable answer. The payment state is unknown."""


@dataclass
class Result:
    paid: bool
    transaction_id: str = ""
    amount: Decimal | None = None
    reference: str = ""
    message: str = ""


def _decimal(value):
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _json(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=TIMEOUT, **kwargs)
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise GatewayError("The payment service is not responding.") from exc
    if not isinstance(data, dict):
        raise GatewayError("Unexpected answer from the payment service.")
    return data


class Bkash:
    """bKash Tokenized Checkout (URL based), API v1.2.0-beta."""
    code = "bkash"

    def __init__(self):
        self.conf = settings.BKASH
        host = "tokenized.sandbox.bka.sh" if self.conf["sandbox"] else "tokenized.pay.bka.sh"
        self.base = f"https://{host}/v1.2.0-beta/tokenized/checkout"

    @property
    def is_configured(self):
        return all(self.conf[k] for k in ("app_key", "app_secret", "username", "password"))

    def _token(self):
        key = f"bkash-token-{self.conf['sandbox']}"
        if token := cache.get(key):
            return token
        data = _json("POST", f"{self.base}/token/grant",
                     headers={"username": self.conf["username"], "password": self.conf["password"]},
                     json={"app_key": self.conf["app_key"], "app_secret": self.conf["app_secret"]})
        if not data.get("id_token"):
            raise GatewayError("bKash rejected the merchant credentials.")
        cache.set(key, data["id_token"], 50 * 60)
        return data["id_token"]

    def _post(self, path, body):
        return _json("POST", f"{self.base}/{path}", json=body,
                     headers={"Authorization": self._token(), "X-APP-Key": self.conf["app_key"]})

    def create(self, payment, callback_url, ip):
        data = self._post("create", {
            "mode": "0011", "payerReference": payment.order.phone, "callbackURL": callback_url,
            "amount": f"{payment.amount:.2f}", "currency": "BDT", "intent": "sale",
            "merchantInvoiceNumber": payment.reference,
        })
        if data.get("statusCode") != "0000" or not data.get("bkashURL"):
            raise GatewayError(data.get("statusMessage") or "bKash could not start the payment.")
        return data["paymentID"], data["bkashURL"]

    def confirm(self, payment):
        """Capture an approved payment, then fall back to a status query if it is unclear."""
        try:
            result = self._result(self._post("execute", {"paymentID": payment.gateway_id}))
            if result.paid:
                return result
        except GatewayError:
            pass
        return self.query(payment)

    def query(self, payment):
        data = self._post("payment/status", {"paymentID": payment.gateway_id})
        if data.get("statusCode") != "0000":
            raise GatewayError(data.get("statusMessage") or "bKash could not check the payment.")
        return self._result(data)

    @staticmethod
    def _result(data):
        paid = (data.get("statusCode") == "0000" and data.get("transactionStatus") == "Completed"
                and data.get("currency") == "BDT" and bool(data.get("trxID")))
        return Result(
            paid=paid, transaction_id=data.get("trxID") or "", amount=_decimal(data.get("amount")),
            reference=data.get("merchantInvoiceNumber") or data.get("merchantInvoice") or "",
            message=data.get("statusMessage") or data.get("transactionStatus") or "",
        )


class Nagad:
    """Nagad online payment API v0.2.0 (RSA encrypted and signed)."""
    code = "nagad"

    def __init__(self):
        self.conf = settings.NAGAD
        self.base = ("http://sandbox.mynagad.com:10080/remote-payment-gateway-1.0/api/dfs"
                     if self.conf["sandbox"] else "https://api.mynagad.com/api/dfs")

    @property
    def is_configured(self):
        return all(self.conf[k] for k in ("merchant_id", "merchant_number", "gateway_public_key",
                                          "merchant_private_key"))

    def _keys(self):
        try:
            public = serialization.load_der_public_key(base64.b64decode(self.conf["gateway_public_key"]))
            private = serialization.load_der_private_key(
                base64.b64decode(self.conf["merchant_private_key"]), password=None)
        except (ValueError, TypeError) as exc:
            raise GatewayError("The Nagad keys in .env are not valid.") from exc
        return public, private

    def _seal(self, payload):
        public, private = self._keys()
        raw = json.dumps(payload).encode()
        return {
            "sensitiveData": base64.b64encode(public.encrypt(raw, padding.PKCS1v15())).decode(),
            "signature": base64.b64encode(private.sign(raw, padding.PKCS1v15(), hashes.SHA256())).decode(),
        }

    def _open(self, data):
        if not data.get("sensitiveData") or not data.get("signature"):
            raise GatewayError(data.get("message") or "Nagad could not start the payment.")
        public, private = self._keys()
        try:
            raw = private.decrypt(base64.b64decode(data["sensitiveData"]), padding.PKCS1v15())
            public.verify(base64.b64decode(data["signature"]), raw, padding.PKCS1v15(), hashes.SHA256())
            return json.loads(raw)
        except Exception as exc:
            raise GatewayError("Nagad's answer failed the security check.") from exc

    def create(self, payment, callback_url, ip):
        headers = {"X-KM-Api-Version": "v-0.2.0", "X-KM-IP-V4": ip, "X-KM-Client-Type": "PC_WEB"}
        now = timezone.localtime().strftime("%Y%m%d%H%M%S")
        merchant = self.conf["merchant_id"]
        first = self._open(_json(
            "POST", f"{self.base}/check-out/initialize/{merchant}/{payment.reference}", headers=headers,
            json={"accountNumber": self.conf["merchant_number"], "dateTime": now, **self._seal({
                "merchantId": merchant, "datetime": now, "orderId": payment.reference,
                "challenge": get_random_string(40, "0123456789abcdef")})}))
        ref = first.get("paymentReferenceId")
        if not ref:
            raise GatewayError("Nagad could not start the payment.")
        done = _json("POST", f"{self.base}/check-out/complete/{ref}", headers=headers, json={
            **self._seal({"merchantId": merchant, "orderId": payment.reference, "currencyCode": "050",
                          "amount": f"{payment.amount:.2f}", "challenge": first.get("challenge")}),
            "merchantCallbackURL": callback_url,
        })
        if done.get("status") != "Success" or not done.get("callBackUrl"):
            raise GatewayError(done.get("message") or "Nagad could not start the payment.")
        return ref, done["callBackUrl"]

    def confirm(self, payment):
        return self.query(payment)

    def query(self, payment):
        data = _json("GET", f"{self.base}/verify/payment/{payment.gateway_id}")
        if not data.get("status"):
            raise GatewayError(data.get("message") or "Nagad could not check the payment.")
        return Result(
            paid=(data["status"] == "Success" and data.get("merchantId") == self.conf["merchant_id"]
                  and bool(data.get("issuerPaymentRefNo"))),
            transaction_id=data.get("issuerPaymentRefNo") or "", amount=_decimal(data.get("amount")),
            reference=data.get("orderId") or "", message=data["status"],
        )


GATEWAYS = {"bkash": Bkash, "nagad": Nagad}


def get_gateway(code):
    return GATEWAYS[code]()


def payment_methods():
    """Methods for the checkout page; unconfigured gateways are shown but switched off."""
    return [
        {"code": "cod", "label": "Cash on Delivery", "hint": "Pay in cash when your order arrives.",
         "icon": "banknote", "available": True},
        {"code": "bkash", "label": "bKash", "hint": "You will be taken to bKash to pay securely.",
         "icon": "smartphone", "available": Bkash().is_configured, "sandbox": settings.BKASH["sandbox"]},
        {"code": "nagad", "label": "Nagad", "hint": "You will be taken to Nagad to pay securely.",
         "icon": "smartphone", "available": Nagad().is_configured, "sandbox": settings.NAGAD["sandbox"]},
    ]
