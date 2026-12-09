from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class Promotion(models.Model):
    """A scheduled or flash sale. While it runs it sets each product's discount price, and afterwards it puts back
    the discount price that was there before (unless staff changed it meanwhile)."""
    class Kind(models.TextChoices):
        PERCENT = "percent", "Percentage off"
        FIXED = "fixed", "Fixed amount off (BDT)"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        RUNNING = "running", "Running"
        ENDED = "ended", "Ended"
        CANCELLED = "cancelled", "Cancelled"

    name = models.CharField(max_length=80)
    is_flash = models.BooleanField("flash sale", default=False)
    kind = models.CharField("type", max_length=10, choices=Kind, default=Kind.PERCENT)
    value = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("1"))])
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    products = models.ManyToManyField("catalog.Product", blank=True, related_name="+")
    categories = models.ManyToManyField("catalog.Category", blank=True, related_name="+",
                                        help_text="Every product in these categories (and their subcategories).")
    status = models.CharField(max_length=10, choices=Status, default=Status.SCHEDULED, db_index=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.kind == self.Kind.PERCENT and self.value and self.value >= 100:
            raise ValidationError({"value": "A percentage must be below 100."})
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "The end must be after the start."})


class PromotionItem(models.Model):
    promotion = models.ForeignKey(Promotion, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    previous_discount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    applied_price = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["promotion", "product"], name="one_item_per_product")]


class Campaign(models.Model):
    """An email to subscribers or customers. Sent in the background, in small batches."""
    class Audience(models.TextChoices):
        SUBSCRIBERS = "subscribers", "Newsletter subscribers"
        CUSTOMERS = "customers", "All customers with an account"
        VIP = "vip", "VIP customers"
        GROUP = "group", "One customer group"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        QUEUED = "queued", "Waiting to send"
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Stopped"

    name = models.CharField("internal name", max_length=80)
    audience = models.CharField(max_length=12, choices=Audience, default=Audience.SUBSCRIBERS)
    group = models.ForeignKey("accounts.CustomerGroup", null=True, blank=True, on_delete=models.SET_NULL)
    subject = models.CharField(max_length=120)
    body = models.TextField(max_length=10000, help_text="Plain text. An unsubscribe link is added automatically.")
    utm_campaign = models.SlugField("campaign tag", max_length=60, blank=True,
                                    help_text="Add ?utm_campaign=<tag> to links in the email to count its sales.")
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT, editable=False)
    recipients = models.PositiveIntegerField(default=0, editable=False)
    sent_count = models.PositiveIntegerField(default=0, editable=False)
    failed_count = models.PositiveIntegerField(default=0, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.audience == self.Audience.GROUP and not self.group_id:
            raise ValidationError({"group": "Choose the customer group."})


class DailyVisit(models.Model):
    """Visitors per day, counted once per browser per day without storing anything about them."""
    day = models.DateField(unique=True)
    visitors = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-day"]


class SmsMessage(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Not sent (SMS not set up)"

    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    phone = models.CharField(max_length=20)
    text = models.CharField(max_length=480)
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED, db_index=True)
    response = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
