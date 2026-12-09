"""Courier connections. Each one stays switched off until its credentials are in .env.

The request formats follow each courier's merchant API documentation. Before going live, test every courier in its
sandbox with your own merchant account, because couriers change their APIs without notice.
Nothing here records a booking unless the courier's own reply contains a consignment.
"""
import logging
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)
TIMEOUT = 20


class CourierError(Exception):
    """The courier refused or could not be reached; the message can be shown to staff."""


@dataclass
class Booking:
    consignment_id: str
    tracking_code: str
    courier_status: str
    charge: object = None


# What a courier's own status words mean for us.
DELIVERED, RETURNING, RETURNED, CANCELLED, IN_TRANSIT = "delivered", "returning", "returned", "cancelled", "in_transit"


class Gateway:
    code = name = ""
    needs = []  # settings keys that must be filled in
    docs = ""

    @property
    def conf(self):
        return settings.COURIERS.get(self.code, {})

    @property
    def is_configured(self):
        return all(self.conf.get(k) for k in self.needs)

    @property
    def missing(self):
        return [f"{self.code.upper()}_{k.upper()}" for k in self.needs if not self.conf.get(k)]

    def book(self, order, cod_amount, options):
        raise NotImplementedError

    def status(self, shipment):
        """Returns (courier's own words, our meaning or '')."""
        raise NotImplementedError

    def tracking_url(self, shipment):
        return ""

    def _call(self, method, url, **kwargs):
        try:
            response = requests.request(method, url, timeout=TIMEOUT, **kwargs)
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("%s request failed: %s", self.name, exc)
            raise CourierError(f"{self.name} could not be reached. Please try again.") from exc
        if response.status_code >= 400:
            log.warning("%s refused: %s %s", self.name, response.status_code, str(data)[:500])
            raise CourierError(f"{self.name} refused the request: {_message(data)}")
        return data


def _message(data):
    if isinstance(data, dict):
        for key in ("message", "errors", "error", "msg"):
            if data.get(key):
                return str(data[key])[:200]
    return "no reason given"


class Steadfast(Gateway):
    code, name = "steadfast", "Steadfast Courier"
    needs = ["api_key", "secret_key"]
    docs = "https://steadfast.com.bd (Merchant panel > API)"
    base = "https://portal.packzy.com/api/v1"
    meaning = {"delivered": DELIVERED, "partial_delivered": DELIVERED, "cancelled": RETURNING,
               "in_review": "", "pending": IN_TRANSIT, "hold": IN_TRANSIT}

    def headers(self):
        return {"Api-Key": self.conf["api_key"], "Secret-Key": self.conf["secret_key"],
                "Content-Type": "application/json"}

    def book(self, order, cod_amount, options):
        data = self._call("POST", f"{self.base}/create_order", headers=self.headers(), json={
            "invoice": order.number, "recipient_name": order.full_name[:100], "recipient_phone": order.phone,
            "recipient_address": f"{order.address}, {order.area}, {order.district}"[:250],
            "cod_amount": int(cod_amount), "note": (options.get("note") or order.note)[:200]})
        consignment = data.get("consignment") or {}
        if not consignment.get("consignment_id"):
            raise CourierError(f"Steadfast did not create the parcel: {_message(data)}")
        return Booking(str(consignment["consignment_id"]), consignment.get("tracking_code", ""),
                       consignment.get("status", ""))

    def status(self, shipment):
        data = self._call("GET", f"{self.base}/status_by_cid/{shipment.consignment_id}", headers=self.headers())
        words = str(data.get("delivery_status", ""))
        return words, self.meaning.get(words, "")

    def tracking_url(self, shipment):
        return f"https://steadfast.com.bd/t/{shipment.tracking_code}" if shipment.tracking_code else ""


class Pathao(Gateway):
    code, name = "pathao", "Pathao Courier"
    needs = ["client_id", "client_secret", "username", "password", "store_id"]
    docs = "https://merchant.pathao.com (Developers API)"
    meaning = {"Delivered": DELIVERED, "Partial Delivery": DELIVERED, "Return": RETURNING, "Returned": RETURNED,
               "Paid Return": RETURNED, "Cancelled": CANCELLED, "Pickup Cancelled": CANCELLED,
               "Picked": IN_TRANSIT, "In Transit": IN_TRANSIT, "At the Sorting HUB": IN_TRANSIT,
               "Assigned for Delivery": IN_TRANSIT, "On Hold": IN_TRANSIT}

    @property
    def base(self):
        return ("https://courier-api-sandbox.pathao.com" if self.conf.get("sandbox")
                else "https://api-hermes.pathao.com")

    def token(self):
        key = f"pathao-token:{self.conf['client_id']}"
        if cached := cache.get(key):
            return cached
        data = self._call("POST", f"{self.base}/aladdin/api/v1/issue-token", json={
            "client_id": self.conf["client_id"], "client_secret": self.conf["client_secret"],
            "username": self.conf["username"], "password": self.conf["password"], "grant_type": "password"})
        if not data.get("access_token"):
            raise CourierError("Pathao did not accept the API credentials.")
        cache.set(key, data["access_token"], max(int(data.get("expires_in", 3600)) - 300, 60))
        return data["access_token"]

    def headers(self):
        return {"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"}

    def book(self, order, cod_amount, options):
        body = {
            "store_id": int(self.conf["store_id"]), "merchant_order_id": order.number,
            "recipient_name": order.full_name[:100], "recipient_phone": order.phone,
            "recipient_address": f"{order.address}, {order.area}, {order.district}"[:220],
            "delivery_type": 48, "item_type": 2, "item_quantity": max(1, sum(i.quantity for i in order.items.all())),
            "item_weight": float(options.get("weight") or 0.5), "amount_to_collect": int(cod_amount),
            "special_instruction": (options.get("note") or order.note)[:200],
        }
        for key in ("city", "zone", "area"):  # Pathao's own location numbers, when staff choose them
            if options.get(key):
                body[f"recipient_{key}"] = int(options[key])
        data = self._call("POST", f"{self.base}/aladdin/api/v1/orders", headers=self.headers(), json=body)
        info = data.get("data") or {}
        if not info.get("consignment_id"):
            raise CourierError(f"Pathao did not create the parcel: {_message(data)}")
        return Booking(str(info["consignment_id"]), str(info["consignment_id"]), info.get("order_status", ""),
                       info.get("delivery_fee"))

    def status(self, shipment):
        data = self._call("GET", f"{self.base}/aladdin/api/v1/orders/{shipment.consignment_id}/info",
                          headers=self.headers())
        words = str((data.get("data") or {}).get("order_status", ""))
        return words, self.meaning.get(words, "")


class RedX(Gateway):
    code, name = "redx", "RedX"
    needs = ["token"]
    docs = "https://redx.com.bd (Merchant panel > Developer API)"
    meaning = {"delivered": DELIVERED, "agent-returning": RETURNING, "returned": RETURNED,
               "cancelled": CANCELLED, "pickup-pending": "", "ready-for-delivery": IN_TRANSIT,
               "delivery-in-progress": IN_TRANSIT, "agent-hold": IN_TRANSIT}

    @property
    def base(self):
        return ("https://sandbox.redx.com.bd/v1.0.0-beta" if self.conf.get("sandbox")
                else "https://openapi.redx.com.bd/v1.0.0-beta")

    def headers(self):
        return {"API-ACCESS-TOKEN": f"Bearer {self.conf['token']}", "Content-Type": "application/json"}

    def book(self, order, cod_amount, options):
        if not options.get("area_id"):
            raise CourierError("Choose the RedX delivery area first.")
        data = self._call("POST", f"{self.base}/parcel", headers=self.headers(), json={
            "customer_name": order.full_name[:100], "customer_phone": order.phone,
            "delivery_area": options.get("area_name") or order.area, "delivery_area_id": int(options["area_id"]),
            "customer_address": f"{order.address}, {order.area}, {order.district}"[:250],
            "merchant_invoice_id": order.number, "cash_collection_amount": str(int(cod_amount)),
            "parcel_weight": int(float(options.get("weight") or 0.5) * 1000), "value": str(int(order.total)),
            "instruction": (options.get("note") or order.note)[:200]})
        if not data.get("tracking_id"):
            raise CourierError(f"RedX did not create the parcel: {_message(data)}")
        return Booking(str(data["tracking_id"]), str(data["tracking_id"]), "pickup-pending")

    def status(self, shipment):
        data = self._call("GET", f"{self.base}/parcel/info/{shipment.consignment_id}", headers=self.headers())
        words = str((data.get("parcel") or {}).get("status", ""))
        return words, self.meaning.get(words, "")

    def tracking_url(self, shipment):
        return f"https://redx.com.bd/track-parcel/?trackingId={shipment.tracking_code}" if shipment.tracking_code else ""


class Manual(Gateway):
    """A parcel handed to any other courier or the shop's own rider: staff type the details."""
    code, name = "manual", "Other courier or own rider"

    @property
    def is_configured(self):
        return True

    def book(self, order, cod_amount, options):
        return Booking("", options.get("tracking_code", "")[:60], "", options.get("charge"))

    def status(self, shipment):
        return shipment.courier_status, ""


GATEWAYS = {g.code: g for g in (Steadfast(), Pathao(), RedX(), Manual())}


def get_gateway(code):
    return GATEWAYS[code]


def couriers():
    return [{"code": g.code, "name": g.name, "available": g.is_configured, "missing": g.missing, "docs": g.docs}
            for g in GATEWAYS.values()]
