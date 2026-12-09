import secrets
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Upper
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import DISTRICT_CHOICES
from apps.catalog.models import Product, ProductVariant


class Coupon(models.Model):
    class Kind(models.TextChoices):
        PERCENT = "percent", "Percentage off"
        FIXED = "fixed", "Fixed amount off (BDT)"

    code = models.CharField(max_length=30, unique=True)
    kind = models.CharField("type", max_length=10, choices=Kind, default=Kind.PERCENT)
    value = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    min_order = models.DecimalField("minimum order (BDT)", max_digits=10, decimal_places=2, default=0,
                                    validators=[MinValueValidator(0)])
    max_discount = models.DecimalField("maximum discount (BDT)", max_digits=10, decimal_places=2,
                                       null=True, blank=True, validators=[MinValueValidator(Decimal("1"))])
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField("total uses allowed", null=True, blank=True)
    once_per_customer = models.BooleanField(default=False, help_text="Checked by account or mobile number.")
    used_count = models.PositiveIntegerField("times used", default=0, editable=False)
    is_active = models.BooleanField("active", default=True)

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint(Upper("code"), name="coupon_code_ci_unique")]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def clean(self):
        if self.kind == self.Kind.PERCENT and self.value and self.value > 100:
            raise ValidationError({"value": "A percentage cannot be more than 100."})
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "The end must be after the start."})

    def problem(self, subtotal, user=None, phone=""):
        """Reason this coupon cannot be used, or an empty string."""
        now = timezone.now()
        if not self.is_active or (self.starts_at and now < self.starts_at):
            return "This coupon code is not valid."
        if self.ends_at and now > self.ends_at:
            return "This coupon has expired."
        if self.usage_limit is not None and self.used_count >= self.usage_limit:
            return "This coupon has been fully used."
        if subtotal < self.min_order:
            return f"Spend at least ৳{self.min_order:,.0f} to use this coupon."
        if self.once_per_customer:
            used = Order.objects.filter(coupon=self).exclude(status=Order.Status.CANCELLED)
            who = models.Q()
            if user and user.is_authenticated:
                who |= models.Q(user=user)
            if phone:
                who |= models.Q(phone=phone)
            if who and used.filter(who).exists():
                return "You have already used this coupon."
        return ""

    def discount_for(self, subtotal):
        amount = subtotal * self.value / 100 if self.kind == self.Kind.PERCENT else self.value
        if self.max_discount is not None:
            amount = min(amount, self.max_discount)
        return min(amount.quantize(Decimal("1"), ROUND_HALF_UP), subtotal)


def make_order_number():
    from apps.core.site import site
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    code = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"{site()['BRAND']['order_prefix']}-{timezone.localdate():%y%m%d}-{code}"


class Order(models.Model):
    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
        PENDING = "pending", "Order placed"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Being prepared"
        PACKED = "packed", "Packed"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        RETURNED = "returned", "Returned"
        REFUNDED = "refunded", "Refunded"

    class Method(models.TextChoices):
        COD = "cod", "Cash on Delivery"
        BKASH = "bkash", "bKash"
        NAGAD = "nagad", "Nagad"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PAID = "paid", "Paid"
        REFUND_DUE = "refund_due", "Refund due"
        REFUNDED = "refunded", "Refunded"

    # What staff may change each status to.
    TRANSITIONS = {
        "awaiting_payment": ["cancelled"],
        "pending": ["confirmed", "cancelled"],
        "confirmed": ["processing", "packed", "shipped", "cancelled"],
        "processing": ["packed", "shipped", "cancelled"],
        "packed": ["shipped", "cancelled"],
        "shipped": ["delivered", "returned"],
        "delivered": ["returned"],
        "cancelled": [],
        "returned": [],
        "refunded": [],  # reached only by recording the refund
    }
    # Before the parcel leaves: contact details and the delivery charge may still be corrected.
    EDITABLE = ["awaiting_payment", "pending", "confirmed", "processing", "packed"]

    number = models.CharField(max_length=30, unique=True, default=make_order_number, editable=False)
    token = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="orders")
    full_name = models.CharField(max_length=100)
    phone = models.CharField("mobile number", max_length=20, db_index=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=250)
    area = models.CharField("area / thana", max_length=100)
    district = models.CharField(max_length=40, choices=DISTRICT_CHOICES)
    postcode = models.CharField(max_length=10, blank=True)
    note = models.CharField("delivery note", max_length=300, blank=True)

    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING, db_index=True)
    payment_method = models.CharField(max_length=10, choices=Method)
    payment_status = models.CharField(max_length=12, choices=PaymentStatus, default=PaymentStatus.UNPAID)
    paid_at = models.DateTimeField(null=True, blank=True)

    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    delivery_charge = models.DecimalField(max_digits=10, decimal_places=2)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    coupon = models.ForeignKey(Coupon, null=True, blank=True, on_delete=models.SET_NULL)
    coupon_code = models.CharField(max_length=30, blank=True)
    utm_source = models.CharField("came from", max_length=60, blank=True)
    utm_campaign = models.CharField("campaign", max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="order_status_new"),
            models.Index(fields=["payment_status", "-created_at"], name="order_payment_new"),
            models.Index(fields=["user", "-created_at"], name="order_user_new"),
        ]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("orders:detail", args=[self.token])

    @property
    def next_statuses(self):
        return [(s, self.Status(s).label) for s in self.TRANSITIONS[self.status]]

    @property
    def is_editable(self):
        return self.status in self.EDITABLE

    @property
    def refunded_amount(self):
        return sum((r.amount for r in self.refunds.all()), Decimal(0))

    @property
    def customer_can_cancel(self):
        return (self.status in (self.Status.PENDING, self.Status.AWAITING_PAYMENT)
                and self.payment_status == self.PaymentStatus.UNPAID)

    @property
    def progress(self):
        """Steps for the tracking timeline."""
        steps = ["pending", "confirmed", "processing", "packed", "shipped", "delivered"]
        current = steps.index(self.status) if self.status in steps else -1
        return [{"label": self.Status(s).label, "done": i <= current} for i, s in enumerate(steps)]


class OrderItem(models.Model):
    """A snapshot, so old orders stay correct when products change or are deleted."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, null=True, on_delete=models.SET_NULL)
    variant = models.ForeignKey(ProductVariant, null=True, on_delete=models.SET_NULL)
    name = models.CharField(max_length=150)
    sku = models.CharField(max_length=120)
    options = models.CharField(max_length=80, blank=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                    help_text="Cost price when the order was placed.")
    quantity = models.PositiveSmallIntegerField()
    returned_quantity = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"{self.quantity} x {self.name}"

    @property
    def line_total(self):
        return self.unit_price * self.quantity


class OrderEvent(models.Model):
    """History shown on the tracking page (public) and to staff (all)."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    text = models.CharField(max_length=250)
    is_public = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Refund(models.Model):
    """Money sent back to a customer. Staff record it after sending it."""
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BKASH = "bkash", "bKash"
        NAGAD = "nagad", "Nagad"
        BANK = "bank", "Bank transfer"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("1"))])
    method = models.CharField(max_length=10, choices=Method)
    reference = models.CharField("transaction or reference", max_length=80, blank=True)
    note = models.CharField(max_length=250, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Refund of {self.amount} for {self.order}"
