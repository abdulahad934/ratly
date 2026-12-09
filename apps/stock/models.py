"""Warehouses and the stock ledger.

Inventory.quantity (catalog app) stays the number customers can buy. Every change to it is written here as a
StockMovement with the warehouse it happened in, so each warehouse's stock is the sum of its movements.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Sum
from django.utils import timezone

from apps.catalog.models import ProductVariant


class Warehouse(models.Model):
    name = models.CharField(max_length=80, unique=True)
    code = models.SlugField(max_length=12, unique=True, help_text="Short code, e.g. DHK1.")
    address = models.CharField(max_length=250, blank=True)
    is_default = models.BooleanField("main warehouse", default=False,
                                     help_text="Online orders are taken from here first.")
    is_active = models.BooleanField("in use", default=True)
    priority = models.PositiveSmallIntegerField(default=10, help_text="Lower numbers are used first after the main one.")

    class Meta:
        ordering = ["-is_default", "priority", "name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            Warehouse.objects.exclude(pk=self.pk).update(is_default=False)


class StockMovement(models.Model):
    class Reason(models.TextChoices):
        OPENING = "opening", "Opening balance"
        SALE = "sale", "Sold"
        CANCEL = "cancel", "Order cancelled"
        RETURN = "return", "Customer return"
        PURCHASE = "purchase", "Purchase received"
        COUNT = "count", "Stock count correction"
        DAMAGED = "damaged", "Damaged"
        LOST = "lost", "Lost or missing"
        FOUND = "found", "Found"
        TRANSFER_OUT = "transfer_out", "Moved to another warehouse"
        TRANSFER_IN = "transfer_in", "Moved from another warehouse"
        RECONCILE = "reconcile", "System correction"

    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="movements")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="movements")
    change = models.IntegerField()
    balance_after = models.IntegerField("total stock after")
    reason = models.CharField(max_length=15, choices=Reason)
    note = models.CharField(max_length=200, blank=True)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    purchase_order = models.ForeignKey("PurchaseOrder", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="movements")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["variant", "warehouse"], name="movement_variant_wh"),
            models.Index(fields=["-created_at"], name="movement_recent"),
            models.Index(fields=["reason", "-created_at"], name="movement_reason"),
            models.Index(fields=["order"], name="movement_order"),
        ]

    def __str__(self):
        return f"{self.change:+} {self.variant} ({self.get_reason_display()})"


class Supplier(models.Model):
    name = models.CharField(max_length=120, unique=True)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=250, blank=True)
    notes = models.TextField(blank=True, max_length=2000)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


def make_po_number():
    today = timezone.localdate()
    count = PurchaseOrder.objects.filter(created_at__date=today).count() + 1
    return f"PO-{today:%y%m%d}-{count:03}"


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        PARTIAL = "partial", "Partly received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20, unique=True, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="purchase_orders",
                                  help_text="Where the goods will arrive.")
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT, db_index=True)
    expected_on = models.DateField("expected delivery", null=True, blank=True)
    note = models.CharField(max_length=250, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = make_po_number()
            while PurchaseOrder.objects.filter(number=self.number).exists():
                self.number = self.number[:-3] + f"{int(self.number[-3:]) + 1:03}"
        super().save(*args, **kwargs)

    @property
    def total(self):
        return sum((i.line_total for i in self.items.all()), Decimal(0))

    @property
    def can_receive(self):
        return self.status in (self.Status.ORDERED, self.Status.PARTIAL)


class PurchaseOrderItem(models.Model):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    received_quantity = models.PositiveIntegerField(default=0)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["purchase_order", "variant"], name="one_line_per_variant"),
                       models.CheckConstraint(condition=models.Q(received_quantity__lte=F("quantity")),
                                              name="received_not_above_ordered")]

    @property
    def line_total(self):
        return self.unit_cost * self.quantity

    @property
    def outstanding(self):
        return self.quantity - self.received_quantity


class DamageRecord(models.Model):
    class Source(models.TextChoices):
        STOCK = "stock", "Found damaged in stock"
        RETURN = "return", "Returned damaged by a customer"
        SUPPLIER = "supplier", "Arrived damaged from a supplier"

    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="+")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    source = models.CharField(max_length=10, choices=Source)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    note = models.CharField(max_length=250, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def value(self):
        return (self.unit_cost or Decimal(0)) * self.quantity


def warehouse_balances(variant_ids):
    """{(variant_id, warehouse_id): quantity} from the ledger."""
    rows = StockMovement.objects.filter(variant_id__in=variant_ids).values("variant_id", "warehouse_id").annotate(
        qty=Sum("change")).order_by()
    return {(r["variant_id"], r["warehouse_id"]): r["qty"] for r in rows}
