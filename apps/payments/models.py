import secrets

from django.db import models

from apps.orders.models import Order


def make_reference():
    # Letters and digits only, 20 characters: accepted by both bKash and Nagad.
    return "P" + secrets.token_hex(10)[:19].upper()


class Payment(models.Model):
    """One online payment attempt. SUCCESS is only ever set after the gateway confirms it."""
    class Status(models.TextChoices):
        INITIATED = "initiated", "Started"
        SUCCESS = "success", "Successful"
        FAILED = "failed", "Not completed"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    provider = models.CharField(max_length=10, choices=Order.Method)
    reference = models.CharField(max_length=20, unique=True, default=make_reference, editable=False)
    gateway_id = models.CharField("gateway payment ID", max_length=120, blank=True, db_index=True)
    transaction_id = models.CharField(max_length=120, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status, default=Status.INITIATED)
    message = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint(
            fields=["provider", "transaction_id"], condition=~models.Q(transaction_id=""),
            name="unique_gateway_transaction")]

    def __str__(self):
        return f"{self.get_provider_display()} {self.reference}"
