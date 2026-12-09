from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum


class Courier(models.TextChoices):
    STEADFAST = "steadfast", "Steadfast Courier"
    PATHAO = "pathao", "Pathao Courier"
    REDX = "redx", "RedX"
    MANUAL = "manual", "Other courier or own rider"


class Shipment(models.Model):
    """One parcel handed to a courier. Booking details come only from the courier's own reply."""
    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        IN_TRANSIT = "in_transit", "On the way"
        DELIVERED = "delivered", "Delivered"
        RETURNING = "returning", "Being returned"
        RETURNED = "returned", "Returned to us"
        CANCELLED = "cancelled", "Booking cancelled"

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="shipments")
    courier = models.CharField(max_length=10, choices=Courier)
    consignment_id = models.CharField(max_length=60, blank=True, db_index=True)
    tracking_code = models.CharField(max_length=60, blank=True, db_index=True)
    courier_status = models.CharField("status at the courier", max_length=80, blank=True)
    status = models.CharField(max_length=12, choices=Status, default=Status.BOOKED, db_index=True)
    cod_amount = models.DecimalField("cash to collect", max_digits=12, decimal_places=2, default=0)
    charge = models.DecimalField("courier charge", max_digits=10, decimal_places=2, default=0,
                                 validators=[MinValueValidator(Decimal("0"))])
    settlement = models.ForeignKey("CourierSettlement", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="shipments")
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    booked_at = models.DateTimeField(auto_now_add=True, db_index=True)
    synced_at = models.DateTimeField("last checked", null=True, blank=True)

    class Meta:
        ordering = ["-booked_at", "-id"]
        indexes = [models.Index(fields=["courier", "status"], name="shipment_courier_status")]

    def __str__(self):
        return f"{self.get_courier_display()} {self.tracking_code or self.consignment_id or self.pk}"

    @property
    def is_open(self):
        return self.status in (self.Status.BOOKED, self.Status.IN_TRANSIT, self.Status.RETURNING)

    @property
    def tracking_url(self):
        from .gateways import get_gateway
        return get_gateway(self.courier).tracking_url(self)

    @property
    def payable(self):
        """What the courier owes us for this parcel: cash collected minus their charge."""
        collected = self.cod_amount if self.status == self.Status.DELIVERED else Decimal(0)
        return collected - self.charge


class CourierSettlement(models.Model):
    """A payment received from a courier for delivered cash-on-delivery parcels."""
    courier = models.CharField(max_length=10, choices=Courier)
    reference = models.CharField("payment reference", max_length=80, blank=True)
    received_on = models.DateField()
    amount_received = models.DecimalField(max_digits=12, decimal_places=2,
                                          validators=[MinValueValidator(Decimal("0"))])
    note = models.CharField(max_length=250, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_on", "-id"]

    def __str__(self):
        return f"{self.get_courier_display()} {self.received_on}"

    def figures(self):
        rows = self.shipments.aggregate(cash=Sum("cod_amount"), charges=Sum("charge"))
        cash, charges = rows["cash"] or Decimal(0), rows["charges"] or Decimal(0)
        return {"cash": cash, "charges": charges, "expected": cash - charges,
                "difference": self.amount_received - (cash - charges)}
