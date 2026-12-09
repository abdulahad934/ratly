from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Avg, Count, F, Q
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils.text import slugify

from apps.core.fields import SafeImageField


class SluggedModel(models.Model):
    slug = models.SlugField("web address", max_length=120, unique=True, blank=True,
                            help_text="Leave empty to create automatically.")

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:100] or "item"
            self.slug, n = base, 2
            while type(self).objects.filter(slug=self.slug).exclude(pk=self.pk).exists():
                self.slug, n = f"{base}-{n}", n + 1
        super().save(*args, **kwargs)


class Category(SluggedModel):
    name = models.CharField(max_length=80)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children",
        help_text="Leave empty for a main category shown in the menu.",
    )
    menu_label = models.CharField(max_length=30, blank=True, help_text="Short name for the menu, e.g. Women.")
    group = models.CharField("menu heading", max_length=40, blank=True, help_text=(
        "For subcategories: the heading they sit under in the large menu, e.g. Winter wear."))
    description = models.CharField(max_length=250, blank=True)
    image = SafeImageField(upload_to="categories", blank=True)
    menu_image = SafeImageField("second menu photo", upload_to="categories", blank=True,
                                help_text="For main categories: an extra photo in the large menu.")
    is_trending = models.BooleanField("trending", default=False,
                                      help_text="Show under Trending Categories on the homepage (needs a photo).")
    is_active = models.BooleanField("visible", default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return f"{self.parent.name} / {self.name}" if self.parent_id else self.name

    def clean(self):
        if self.parent_id and (
            self.parent_id == self.pk or self.parent.parent_id or (self.pk and self.children.exists())
        ):
            raise ValidationError({"parent": "Categories can only be two levels deep."})

    def get_absolute_url(self):
        if self.parent_id:
            return reverse("catalog:category", args=[self.parent.slug]) + f"?sub={self.slug}"
        return reverse("catalog:category", args=[self.slug])

    @property
    def label(self):
        return self.menu_label or self.name


class Size(models.Model):
    name = models.CharField(max_length=20, unique=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class Color(models.Model):
    name = models.CharField(max_length=40, unique=True)
    hex_code = models.CharField("colour code", max_length=7, default="#000000",
                                validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a code like #C9A66B.")])

    class Meta:
        ordering = ["name"]
        verbose_name = "colour"

    def __str__(self):
        return self.name


class ProductQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(Q(category__parent=None) | Q(category__parent__is_active=True),
                           status=Product.Status.ACTIVE, category__is_active=True)

    def for_cards(self):
        return self.annotate(final_price=Coalesce("discount_price", "price")).select_related(
            "category__parent").prefetch_related(
            "images", "variants__inventory", "variants__color", "variants__size")

    def on_sale(self):
        return self.filter(discount_price__isnull=False)


class Product(SluggedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft (hidden)"
        ACTIVE = "active", "Active (on sale)"
        ARCHIVED = "archived", "Archived (hidden)"

    name = models.CharField(max_length=150)
    sku = models.CharField("SKU", max_length=40, unique=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    description = models.TextField(blank=True)
    details = models.TextField("fabric and care", blank=True)
    price = models.DecimalField("price (BDT)", max_digits=10, decimal_places=2,
                                validators=[MinValueValidator(Decimal("1"))])
    discount_price = models.DecimalField("discount price (BDT)", max_digits=10, decimal_places=2,
                                         null=True, blank=True, validators=[MinValueValidator(Decimal("1"))])
    cost_price = models.DecimalField("cost price (BDT)", max_digits=10, decimal_places=2, null=True, blank=True,
                                     validators=[MinValueValidator(Decimal("0"))],
                                     help_text="What one piece costs you. Used for profit; never shown to customers.")
    barcode = models.CharField(max_length=40, blank=True, db_index=True, help_text="EAN, UPC or your own code.")
    seo_title = models.CharField("search engine title", max_length=70, blank=True)
    seo_description = models.CharField("search engine description", max_length=160, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.ACTIVE, db_index=True)
    is_featured = models.BooleanField("featured", default=False)
    is_new_arrival = models.BooleanField("new arrival", default=False)
    is_bestseller = models.BooleanField("bestseller", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "-created_at"], name="product_status_new")]
        constraints = [models.CheckConstraint(
            condition=Q(discount_price__isnull=True) | Q(discount_price__lt=F("price")),
            name="discount_below_price",
            violation_error_message="The discount price must be lower than the price.",
        )]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("catalog:product", args=[self.slug])

    @property
    def current_price(self):
        return self.price if self.discount_price is None else self.discount_price

    @property
    def margin_percent(self):
        """Profit on the current price, as a percentage of that price."""
        if self.cost_price is None or not self.current_price:
            return None
        return round((self.current_price - self.cost_price) * 100 / self.current_price, 1)

    @property
    def discount_percent(self):
        if self.discount_price is None:
            return 0
        return int((self.price - self.discount_price) * 100 / self.price)

    @property
    def main_category(self):
        return self.category.parent or self.category

    # The helpers below iterate .all() so product grids can prefetch everything.
    @property
    def primary_image(self):
        return next(iter(self.images.all()), None)

    @property
    def hover_image(self):
        images = list(self.images.all())
        return images[1] if len(images) > 1 else None

    @property
    def stock(self):
        return sum(v.stock for v in self.variants.all())

    @property
    def sizes(self):
        return sorted({v.size for v in self.variants.all() if v.size}, key=lambda s: (s.order, s.name))

    @property
    def colors(self):
        return sorted({v.color for v in self.variants.all() if v.color}, key=lambda c: c.name)

    @property
    def single_variant(self):
        variants = list(self.variants.all())
        return variants[0] if len(variants) == 1 else None

    def rating_summary(self):
        return self.reviews.filter(is_approved=True).aggregate(average=Avg("rating"), count=Count("id"))


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = SafeImageField(upload_to="products")
    alt_text = models.CharField("description", max_length=150, blank=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"Image of {self.product}"


class ProductVariant(models.Model):
    """One purchasable size/colour combination."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.ForeignKey(Size, null=True, blank=True, on_delete=models.PROTECT)
    color = models.ForeignKey(Color, null=True, blank=True, on_delete=models.PROTECT, verbose_name="colour")
    barcode = models.CharField(max_length=40, blank=True, db_index=True)

    class Meta:
        ordering = ["color__name", "size__order", "id"]
        # Four rules because databases treat empty values as different from each other.
        constraints = [
            models.UniqueConstraint(fields=["product", "size", "color"], name="unique_variant"),
            models.UniqueConstraint(fields=["product", "size"], condition=Q(color=None), name="unique_size_only"),
            models.UniqueConstraint(fields=["product", "color"], condition=Q(size=None), name="unique_color_only"),
            models.UniqueConstraint(fields=["product"], condition=Q(size=None, color=None), name="unique_plain"),
        ]

    def __str__(self):
        return f"{self.product.name} ({self.label})" if self.label else self.product.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        Inventory.objects.get_or_create(variant=self)

    @property
    def label(self):
        return " / ".join(str(x) for x in (self.color, self.size) if x)

    @property
    def sku(self):
        parts = [self.product.sku] + [slugify(x.name).upper() for x in (self.color, self.size) if x]
        return "-".join(parts)

    @property
    def stock(self):
        inventory = getattr(self, "inventory", None)
        return inventory.quantity if inventory else 0


class Inventory(models.Model):
    variant = models.OneToOneField(ProductVariant, on_delete=models.CASCADE, related_name="inventory")
    quantity = models.PositiveIntegerField(default=0)
    low_stock_level = models.PositiveIntegerField(default=3)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "inventory"

    def __str__(self):
        return f"{self.variant}: {self.quantity}"


class Collection(SluggedModel):
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=250, blank=True)
    image = SafeImageField(upload_to="collections")
    products = models.ManyToManyField(Product, blank=True, related_name="collections")
    is_featured = models.BooleanField("show on homepage", default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("catalog:collection", args=[self.slug])


class Review(models.Model):
    """Only customers with a delivered order may review; staff approve before publishing."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    title = models.CharField(max_length=100, blank=True)
    body = models.TextField("review", max_length=2000)
    is_approved = models.BooleanField("approved", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_approved", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["product", "user"], name="one_review_per_customer")]

    def __str__(self):
        return f"{self.rating}/5 for {self.product}"
