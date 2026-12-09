from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from apps.core.fields import SafeImageField


class Expense(models.Model):
    """Money spent running the business, for profit and loss."""
    class Category(models.TextChoices):
        RENT = "rent", "Rent"
        SALARIES = "salaries", "Salaries and wages"
        MARKETING = "marketing", "Advertising and marketing"
        PACKAGING = "packaging", "Packaging"
        DELIVERY = "delivery", "Delivery and courier (not per parcel)"
        UTILITIES = "utilities", "Electricity, internet and phone"
        SOFTWARE = "software", "Website and software"
        FEES = "fees", "Bank and payment fees"
        OTHER = "other", "Other"

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        BKASH = "bkash", "bKash"
        NAGAD = "nagad", "Nagad"
        CARD = "card", "Card"

    spent_on = models.DateField("date", default=timezone.localdate, db_index=True)
    category = models.CharField(max_length=12, choices=Category, db_index=True)
    description = models.CharField(max_length=200)
    amount = models.DecimalField("amount (BDT)", max_digits=12, decimal_places=2,
                                 validators=[MinValueValidator(Decimal("0.01"))])
    paid_with = models.CharField(max_length=6, choices=Method, default=Method.CASH)
    reference = models.CharField(max_length=80, blank=True)
    receipt = SafeImageField(upload_to="receipts", blank=True, help_text="Optional photo of the receipt.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-spent_on", "-id"]

    def __str__(self):
        return f"{self.description} ({self.amount})"
