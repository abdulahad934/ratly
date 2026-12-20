import re

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower

DISTRICTS = """Bagerhat Bandarban Barguna Barishal Bhola Bogura Brahmanbaria Chandpur Chapainawabganj Chattogram
Chuadanga Cox's_Bazar Cumilla Dhaka Dinajpur Faridpur Feni Gaibandha Gazipur Gopalganj Habiganj Jamalpur Jashore
Jhalokathi Jhenaidah Joypurhat Khagrachhari Khulna Kishoreganj Kurigram Kushtia Lakshmipur Lalmonirhat Madaripur
Magura Manikganj Meherpur Moulvibazar Munshiganj Mymensingh Naogaon Narail Narayanganj Narsingdi Natore Netrokona
Nilphamari Noakhali Pabna Panchagarh Patuakhali Pirojpur Rajbari Rajshahi Rangamati Rangpur Satkhira Shariatpur
Sherpur Sirajganj Sunamganj Sylhet Tangail Thakurgaon""".split()
DISTRICT_CHOICES = [(d.replace("_", " "),) * 2 for d in DISTRICTS]


BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def normalise_phone(value):
    """Return a Bangladeshi mobile number as 01XXXXXXXXX or raise ValidationError. Bengali digits are fine."""
    digits = re.sub(r"[\s\-()]", "", value or "").translate(BENGALI_DIGITS)
    match = re.fullmatch(r"(?:\+?88)?(01[3-9]\d{8})", digits, re.ASCII)
    if not match:
        raise ValidationError("Enter a valid Bangladeshi mobile number, for example 01712345678.")
    return match.group(1)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("An email address is required")
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        return self.create_user(email, password, **{**extra, "is_staff": True, "is_superuser": True})


class OptionalEmailField(models.EmailField):
    """Empty for customers who signed up with their mobile number. Stored as NULL (so the unique rule allows many),
    but always "" in Python, so no code that handles an email ever meets None."""

    def from_db_value(self, value, expression, connection):
        return value or ""

    def get_prep_value(self, value):
        return super().get_prep_value(value) or None


class User(AbstractUser):
    """Customers and staff sign in with their email address; customers can also use a verified mobile number."""
    username = None
    email = OptionalEmailField("email address", unique=True, null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), name="user_email_ci_unique")]

    def __str__(self):
        return self.label

    @property
    def label(self):
        """Something to call this person by when there is no name: the email, or the mobile number."""
        if self.email:
            return self.email
        account = PhoneAccount.objects.filter(user=self).first() if self.pk else None
        return account.phone if account else f"Customer {self.pk}"


class CustomerGroup(models.Model):
    """Hand-picked groups such as VIP or Wholesale, used for filtering and email campaigns."""
    name = models.CharField(max_length=50, unique=True)
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CustomerProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField(max_length=20, blank=True, db_index=True)
    customer_groups = models.ManyToManyField(CustomerGroup, blank=True, related_name="profiles")
    cod_blocked = models.BooleanField("no cash on delivery", default=False,
                                      help_text="This customer must pay online, for example after refused deliveries.")
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    # Same fields as migration 0005_email_verification (customer-auth branch), which the local database already
    # records: kept here so new profiles can be saved. Email confirmation itself is not switched on in this branch.
    email_verified_at = models.DateTimeField("email confirmed", null=True, blank=True,
                                             help_text="When the customer proved they own the email address.")
    verification_required = models.BooleanField(default=False, help_text=(
        "Must confirm the email before signing in (accounts registered while email confirmation is on)."))

    def __str__(self):
        return f"Profile of {self.user}"


class ShippingAddress(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="addresses")
    full_name = models.CharField(max_length=100)
    phone = models.CharField("mobile number", max_length=20)
    address = models.CharField("house, road, village", max_length=250)
    area = models.CharField("area / thana", max_length=100)
    district = models.CharField(max_length=40, choices=DISTRICT_CHOICES)
    postcode = models.CharField(max_length=10, blank=True)
    is_default = models.BooleanField("use as my default address", default=False)

    class Meta:
        ordering = ["-is_default", "-id"]
        verbose_name_plural = "shipping addresses"

    def __str__(self):
        return f"{self.full_name}, {self.area}, {self.district}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            self.user.addresses.exclude(pk=self.pk).update(is_default=False)


class CustomerNote(models.Model):
    """Private staff notes about a customer."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="staff_notes")
    text = models.CharField(max_length=500)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class GoogleAccount(models.Model):
    """A Google identity linked to one shop account. Google's "sub" never changes, even if the person changes
    their Gmail address, so sign-ins are matched on it rather than on the email."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="google")
    sub = models.CharField("Google account ID", max_length=255, unique=True)
    email = models.EmailField(blank=True)
    picture = models.URLField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Google {self.email} -> {self.user}"


class SocialAccount(models.Model):
    """A Facebook identity linked to one shop account (Google keeps its own GoogleAccount table).
    Matched on the provider's permanent user ID, never on the email address."""

    class Provider(models.TextChoices):
        FACEBOOK = "facebook", "Facebook"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="social_accounts")
    provider = models.CharField(max_length=20, choices=Provider)
    uid = models.CharField("account ID at the provider", max_length=255)
    email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "uid"], name="unique_social_identity"),
            models.UniqueConstraint(fields=["user", "provider"], name="one_social_account_per_provider"),
        ]

    def __str__(self):
        return f"{self.get_provider_display()} {self.email} -> {self.user}"


class PhoneAccount(models.Model):
    """A mobile number its owner proved with an SMS code: it opens the account. (CustomerProfile.phone is only a
    contact number that anyone can type, so it never does.)"""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="phone_account")
    phone = models.CharField("mobile number", max_length=11, unique=True)
    terms_accepted_at = models.DateTimeField("accepted the terms", null=True, blank=True)
    verified_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.phone} -> Customer {self.user_id}"


class PhoneCode(models.Model):
    """One SMS code that was asked for. Only a keyed hash of the code is kept; rows are deleted after two days."""
    phone = models.CharField(max_length=11)
    purpose = models.CharField(max_length=10)
    code_hash = models.CharField(max_length=64)
    consent = models.BooleanField(default=False)
    tries = models.PositiveSmallIntegerField(default=0)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["phone", "created_at"])]
