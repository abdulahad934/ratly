from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (FileExtensionValidator, MaxValueValidator, MinValueValidator,
                                    RegexValidator)
from django.db import models
from django.db.models import Avg, Count, Exists, F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.fields import SafeImageField, validate_image
from apps.marketplace.countries import COUNTRIES, NAMES

# The EU sizes footwear is sold in online: Shop by Size, the catalogue size filter, the product page and the size
# picker of the product cards. Options in other sizes stay in the stock records and in past orders, but are not offered.
EU_SIZES = [str(n) for n in range(37, 45)]

VIDEO_MAX_MB = 50


def validate_video(f):
    """MP4 or WebM up to VIDEO_MAX_MB, checked by the file's own header, not only its name."""
    if getattr(f, "_committed", False):
        return
    if f.size > VIDEO_MAX_MB * 1024 * 1024:
        raise ValidationError(f"The video is too large (maximum {VIDEO_MAX_MB} MB).")
    f.seek(0)
    head = f.read(12)
    f.seek(0)
    if not (head[4:8] == b"ftyp" or head[:4] == b"\x1a\x45\xdf\xa3"):
        raise ValidationError("Upload an MP4 or WebM video.")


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


class StyleFamily(models.TextChoices):
    """The style filter: subcategories of every department are grouped by these (Men's and Women's sneakers)."""
    SANDALS = "sandals", "Sandals & Slides"
    SNEAKERS = "sneakers", "Sneakers & Sports Shoes"
    FORMAL = "formal", "Formal Shoes"
    CASUAL = "casual", "Casual Shoes"
    BOOTS = "boots", "Boots"
    HEELS = "heels", "Heels"
    FLATS = "flats", "Flats & Loafers"
    SCHOOL = "school", "School Shoes"
    OUTDOOR = "outdoor", "Outdoor & Waterproof"
    BRIDAL = "bridal", "Bridal Shoes"


class Category(SluggedModel):
    name = models.CharField(max_length=80)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children",
        help_text="Leave empty for a main category shown in the menu.",
    )
    menu_label = models.CharField(max_length=30, blank=True, help_text="Short name for the menu, e.g. Women.")
    group = models.CharField("menu heading", max_length=40, blank=True, help_text=(
        "For subcategories: the heading they sit under in the large menu, e.g. Winter wear."))
    style = models.CharField("style family", max_length=10, choices=StyleFamily, blank=True, help_text=(
        "For subcategories: the family used by the Style filter and the homepage rows (Sandals, Sneakers...)."))
    needs_size = models.BooleanField("footwear: a size is required", default=False, help_text=(
        "For main categories: every option must have a size before it can be sold."))
    description = models.CharField(max_length=250, blank=True)
    seo_title = models.CharField("search engine title", max_length=70, blank=True,
                                 help_text="Shown in Google and the browser tab. Empty: the name and the shop name.")
    seo_description = models.CharField("search engine description", max_length=160, blank=True,
                                       help_text="Shown under the title in Google. Empty: the description above.")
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


class Brand(SluggedModel):
    name = models.CharField(max_length=60, unique=True)
    description = models.CharField(max_length=250, blank=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


def clean_chart_rows(rows):
    """[[EU, UK, foot length in cm]] as text; UK and cm may be empty. Raises ValidationError on a bad row."""
    cleaned, seen = [], set()
    for n, row in enumerate(rows or [], 1):
        eu, uk, cm = ([str(x).strip() for x in row] + ["", "", ""])[:3]
        if not (eu or uk or cm):
            continue
        for label, value, low, high in (("EU size", eu, 14, 55), ("UK size", uk, 0, 20), ("foot length", cm, 7, 36)):
            if not value and label != "EU size":
                continue
            try:
                number = Decimal(value)
                if not low <= number <= high:
                    raise InvalidOperation
            except InvalidOperation:
                raise ValidationError(f"Line {n}: “{value}” is not a possible {label}.")
        if eu in seen:
            raise ValidationError(f"Line {n}: EU {eu} is listed twice.")
        seen.add(eu)
        cleaned.append([eu, uk, cm])
    return cleaned


class SizeChart(models.Model):
    """EU and UK sizes with the foot length in centimetres, as supplied for a brand or a model."""
    name = models.CharField(max_length=80, help_text="e.g. Men's leather sandals, factory chart.")
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.CASCADE, related_name="size_charts",
                              help_text="Used for every product of this brand that has no chart of its own.")
    department = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   help_text="Optional: only for this department of the brand, e.g. Men.")
    rows = models.JSONField("sizes", default=list)
    source = models.CharField("where the sizes come from", max_length=120, blank=True,
                              help_text="For staff, e.g. Supplier size sheet, March 2027.")
    note = models.CharField("note for customers", max_length=200, blank=True)
    is_general = models.BooleanField(
        "general guide", default=False,
        help_text="Shown on the Size guide page only. It does not count as size information for a product.")
    is_active = models.BooleanField("visible", default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "size guide"

    def __str__(self):
        return self.name

    def clean(self):
        self.rows = clean_chart_rows(self.rows)
        if not self.rows:
            raise ValidationError("Add at least one size.")

    @property
    def has_uk(self):
        return any(row[1] for row in self.rows)

    @property
    def has_cm(self):
        return any(row[2] for row in self.rows)

    @property
    def eu_sizes(self):
        return {row[0] for row in self.rows}


class ProductQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(Q(category__parent=None) | Q(category__parent__is_active=True),
                           status=Product.Status.ACTIVE, category__is_active=True)

    def footwear(self):
        """Products of the departments that need a size (Men, Women, Kids, Unisex)."""
        return self.filter(Q(category__needs_size=True) | Q(category__parent__needs_size=True))

    def for_cards(self):
        approved = Review.objects.genuine().filter(product=OuterRef("pk")).order_by().values("product")
        return self.annotate(
            final_price=Coalesce("discount_price", "price"),
            review_count=Subquery(approved.annotate(n=Count("pk")).values("n")),
            review_average=Subquery(approved.annotate(a=Avg("rating")).values("a")),
        ).select_related(
            "category__parent", "brand").prefetch_related(
            "images", "variants__inventory", "variants__color", "variants__size", "price_tiers")

    def on_sale(self):
        return self.filter(discount_price__isnull=False)

    def wholesale(self):
        return self.filter(Q(moq__gt=1) | Q(pk__in=PriceTier.objects.values("product")))


class Product(SluggedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft (hidden)"
        ACTIVE = "active", "Active (on sale)"
        ARCHIVED = "archived", "Archived (hidden)"

    class Unit(models.TextChoices):
        PIECE = "piece", "piece"
        PAIR = "pair", "pair"
        SET = "set", "set"
        BOX = "box", "box"
        CARTON = "carton", "carton"
        DOZEN = "dozen", "dozen"
        KG = "kg", "kilogram"
        METRE = "metre", "metre"

    class Material(models.TextChoices):
        LEATHER = "leather", "Genuine leather"
        SUEDE = "suede", "Suede"
        NUBUCK = "nubuck", "Nubuck"
        PATENT = "patent", "Patent leather"
        PU = "pu", "PU / synthetic leather"
        MESH = "mesh", "Mesh"
        KNIT = "knit", "Knit"
        CANVAS = "canvas", "Canvas"
        TEXTILE = "textile", "Textile"
        RUBBER = "rubber", "Rubber"
        EVA = "eva", "EVA"
        PVC = "pvc", "PVC"

    class Sole(models.TextChoices):
        RUBBER = "rubber", "Rubber"
        EVA = "eva", "EVA"
        PU = "pu", "PU"
        TPR = "tpr", "TPR"
        TPU = "tpu", "TPU"
        PVC = "pvc", "PVC"
        LEATHER = "leather", "Leather"
        WOOD = "wood", "Wood"
        CORK = "cork", "Cork"

    class Cut(models.TextChoices):
        LOW = "low", "Low-top"
        MID = "mid", "Mid-top"
        HIGH = "high", "High-top"

    class Closure(models.TextChoices):
        LACE = "lace", "Lace-up"
        SLIP_ON = "slip_on", "Slip-on"
        BUCKLE = "buckle", "Buckle"
        HOOK_LOOP = "hook_loop", "Hook and loop"
        ZIP = "zip", "Zip"
        ELASTIC = "elastic", "Elastic"

    name = models.CharField(max_length=150)
    sku = models.CharField("SKU", max_length=40, unique=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    # Footwear facts: fill in only what the supplier has confirmed. Empty facts are not shown to customers.
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.SET_NULL, related_name="products")
    style = models.CharField("style name", max_length=60, blank=True, help_text="e.g. Cap-toe Oxford, T-strap sandal.")
    upper_material = models.CharField(max_length=10, choices=Material, blank=True)
    lining = models.CharField("lining and insole", max_length=60, blank=True, help_text="e.g. Leather lining, foam insole.")
    sole_material = models.CharField("sole", max_length=10, choices=Sole, blank=True)
    closure = models.CharField(max_length=10, choices=Closure, blank=True)
    cut = models.CharField("shoe height", max_length=4, choices=Cut, blank=True, help_text=(
        "Sneakers: low-top, mid-top or high-top. Shown as a filter once products have it."))
    made_in = models.CharField("made in (country)", max_length=2, choices=COUNTRIES, blank=True)
    size_chart = models.ForeignKey(
        SizeChart, null=True, blank=True, on_delete=models.SET_NULL, related_name="products", verbose_name="size guide",
        help_text="The sizes supplied for this model. Leave empty to use the brand's size guide.")
    description = models.TextField(blank=True)
    details = models.TextField("more details", blank=True,
                               help_text="Box contents, warranty, care or anything else buyers should know.")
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
    slider_order = models.PositiveSmallIntegerField(
        "position in the homepage sliders", null=True, blank=True,
        help_text="New Arrivals and Offers show products without a number first, newest first, then the numbered "
                  "ones, 1 before 2. Leave empty for new products.")
    # Wholesale terms (the store sells every product itself).
    moq = models.PositiveIntegerField("minimum order quantity", default=1, validators=[MinValueValidator(1)],
                                      help_text="Fewest units a buyer can order, all options together.")
    unit = models.CharField(max_length=10, choices=Unit, default=Unit.PIECE)
    dropshipping = models.BooleanField("dropshipping available", default=False,
                                       help_text="The store ships single orders directly to the buyer's customer.")
    buyer_protection = models.BooleanField(
        "covered by buyer protection", default=False,
        help_text="Tick only if your published returns and refund policy covers this product.")
    sample_price = models.DecimalField(
        "sample price (BDT)", max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="Price of one sample unit. Leave empty if samples are not offered.")
    sample_max_quantity = models.PositiveSmallIntegerField(
        "most samples per request", default=2, validators=[MinValueValidator(1), MaxValueValidator(20)])
    ships_from = models.CharField("ships from (country)", max_length=2, choices=COUNTRIES, blank=True,
                                  help_text="Leave empty for Bangladesh.")
    ships_from_city = models.CharField("ships from (city)", max_length=60, blank=True)
    dispatch_days = models.PositiveSmallIntegerField(
        "ready to ship within (days)", null=True, blank=True, validators=[MaxValueValidator(120)],
        help_text="Days to prepare an order before it is handed to the carrier. Used for the delivery estimate.")
    video = models.FileField(
        upload_to="products/video", blank=True,
        validators=[FileExtensionValidator(["mp4", "webm"]), validate_video],
        help_text=f"Optional MP4 or WebM, up to {VIDEO_MAX_MB} MB. Shown in the product page gallery.")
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

    # Retail products keep the old limit of 10 per option; wholesale products allow bulk quantities.
    RETAIL_MAX = 10
    WHOLESALE_MAX = 30000

    @property
    def tiers(self):
        """Price tiers, lowest quantity first (iterates .all() so grids can prefetch them)."""
        return sorted(self.price_tiers.all(), key=lambda t: t.min_quantity)

    @property
    def is_wholesale(self):
        return self.moq > 1 or bool(self.tiers)

    @property
    def max_quantity(self):
        return self.WHOLESALE_MAX if self.is_wholesale else self.RETAIL_MAX

    def unit_price(self, quantity):
        """Price of one unit when `quantity` units (all options together) are bought."""
        price = self.current_price
        for tier in self.tiers:
            if quantity >= tier.min_quantity and tier.price < price:
                price = tier.price
        return price

    @property
    def tier_rows(self):
        """[(quantity label, unit price)] for every quantity band a buyer can order, starting at the MOQ."""
        return [(label, price) for _, _, label, price in self.tier_bands]

    @property
    def tier_bands(self):
        """[(first quantity, last quantity or None, label, unit price)], starting at the MOQ."""
        tiers = [t for t in self.tiers if t.min_quantity > self.moq]
        starts = [self.moq] + [t.min_quantity for t in tiers]
        rows = []
        for i, start in enumerate(starts):
            end = starts[i + 1] - 1 if i + 1 < len(starts) else None
            label = f"≥ {start:,}" if end is None else (f"{start:,}" if end == start else f"{start:,}-{end:,}")
            rows.append((start, end, label, self.unit_price(start)))
        return rows

    @property
    def price_range(self):
        """(lowest, highest) unit price a buyer can actually pay; equal when there are no cheaper tiers."""
        prices = [price for _, price in self.tier_rows]
        extras = [v.price_adjustment for v in self.variants.all()] or [Decimal("0")]
        floor = Decimal("0.01")
        return max(floor, min(prices) + min(extras)), max(floor, max(prices) + max(extras))

    @property
    def origin(self):
        """Country code the goods ship from."""
        return self.ships_from or "BD"

    @property
    def origin_name(self):
        place = NAMES.get(self.origin, self.origin)
        return f"{self.ships_from_city}, {place}" if self.ships_from_city else place

    @property
    def offers_samples(self):
        return self.sample_price is not None

    @property
    def uses_options(self):
        """True when any variant has options beyond colour and size (storage, model...)."""
        return any(v.options_key for v in self.variants.all())

    def option_groups(self, variants=None):
        """[(name, [(value, colour code or "", photo or None)])] for the option pickers, in a stable order."""
        groups = {}
        for v in self.variants.all() if variants is None else variants:
            for name, value in v.options:
                values = groups.setdefault(name, {})
                entry = values.setdefault(value, ["", None])
                if name == "Colour" and v.color_id:
                    entry[0] = v.color.hex_code
                if v.image_id and entry[1] is None and name == "Colour":
                    entry[1] = v.image
        if "Size" in groups:  # smallest first, whatever order the options were added in
            rank = {v.size.name: (v.size.order, v.size.name) for v in self.variants.all() if v.size_id}
            groups["Size"] = dict(sorted(groups["Size"].items(), key=lambda item: rank[item[0]]))
        # Colour first: the sizes offered are then the ones in stock in that colour.
        return [(name, [(value, *entry) for value, entry in groups[name].items()])
                for name in sorted(groups, key=lambda name: name != "Colour")]

    def delivery_window(self, days_min, days_max):
        """(earliest, latest) delivery dates for a carrier taking days_min..days_max after dispatch."""
        start = timezone.localdate() + timedelta(days=self.dispatch_days or 0)
        return start + timedelta(days=days_min), start + timedelta(days=days_max)

    @property
    def needs_size(self):
        """Footwear: an option without a size cannot be sold."""
        return self.main_category.needs_size

    @property
    def facts(self):
        """[(name, value)] of the footwear facts that are known."""
        rows = [("Brand", self.brand.name if self.brand_id else ""), ("Style", self.style),
                ("Upper", self.get_upper_material_display()), ("Lining and insole", self.lining),
                ("Sole", self.get_sole_material_display()), ("Closure", self.get_closure_display()),
                ("Height", self.get_cut_display()), ("Made in", NAMES.get(self.made_in, ""))]
        return [row for row in rows if row[1]]

    def chart(self):
        """The size guide supplied for this model, or else for its brand. None when there is none yet."""
        if self.size_chart_id and self.size_chart.is_active:
            return self.size_chart
        if not self.brand_id:
            return None
        charts = list(self.brand.size_charts.filter(is_active=True, is_general=False))
        own = [c for c in charts if c.department_id == self.main_category.pk]
        return next(iter(own or [c for c in charts if not c.department_id]), None)

    def sold_variants(self):
        """The options offered to shoppers: for footwear, the ones in EU_SIZES (and any still missing a size, which
        are shown as unavailable); every option of other products."""
        variants = list(self.variants.all())
        if not self.needs_size:
            return variants
        return [v for v in variants if not v.size_id or v.size.name in EU_SIZES]

    @property
    def sizes_in_stock(self):
        return sorted({v.size for v in self.variants.all() if v.size and v.stock > 0}, key=lambda s: (s.order, s.name))

    @property
    def size_range(self):
        """'40-44' of the sizes in stock, or '' when there are none."""
        names = [s.name for s in self.sizes_in_stock]
        return names[0] if len(names) == 1 else f"{names[0]}\u2013{names[-1]}" if names else ""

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
    def saving(self):
        """Taka saved on one unit while a discount runs: the regular price minus the sale price the card shows, for the
        same option (an option's price difference is added to both, so every option saves the same). 0 without a
        discount."""
        if self.discount_price is None:
            return Decimal("0")
        extra = min([v.price_adjustment for v in self.variants.all()] or [Decimal("0")])
        floor = Decimal("0.01")
        return max(Decimal("0"), max(floor, self.price + extra) - max(floor, self.discount_price + extra))

    @property
    def main_category(self):
        return self.category.parent or self.category

    # The helpers below iterate .all() so product grids can prefetch everything.
    @property
    def primary_image(self):
        return next(iter(self.images.all()), None)

    @property
    def gallery(self):
        """Photos for the card slider, in order, without repeats of the same file."""
        seen, photos = set(), []
        for image in self.images.all():
            if image.image.name and image.image.name not in seen:
                seen.add(image.image.name)
                photos.append(image)
        return photos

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
        return self.reviews.genuine().aggregate(average=Avg("rating"), count=Count("id"))


class PriceTier(models.Model):
    """Wholesale price per unit from a quantity upwards, e.g. 100+ units at ৳450."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="price_tiers")
    min_quantity = models.PositiveIntegerField("from quantity", validators=[MinValueValidator(2)])
    price = models.DecimalField("unit price (BDT)", max_digits=10, decimal_places=2,
                                validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        ordering = ["min_quantity"]
        constraints = [models.UniqueConstraint(fields=["product", "min_quantity"], name="unique_tier_quantity")]

    def __str__(self):
        return f"{self.min_quantity}+ at {self.price}"


class ProductImage(models.Model):
    class View(models.TextChoices):
        """The recommended order of photos in the card slider and on the product page."""
        MAIN = "main", "Main photo"
        FRONT = "front", "Front view"
        SIDE = "side", "Side view"
        BACK = "back", "Back view"
        CLOSE_UP = "closeup", "Close-up"
        FEATURES = "features", "Features"
        PACKAGING = "packaging", "Packaging"
        IN_USE = "inuse", "In use"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = SafeImageField(upload_to="products")
    alt_text = models.CharField("description", max_length=150, blank=True)
    view = models.CharField(max_length=10, choices=View, blank=True,
                            help_text="Optional. Used by Arrange by view to put the photos in the recommended order.")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"Image of {self.product}"


def clean_attributes(value):
    """Normalise [[name, value], ...]: trimmed, no empties, one value per name, at most 6 options."""
    rows, seen = [], set()
    for pair in value or []:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        name, text = (str(x).strip()[:40] for x in pair)
        if name and text and name.lower() not in seen and name.lower() not in ("colour", "color", "size"):
            seen.add(name.lower())
            rows.append([name, text])
    return rows[:6]


class ProductVariant(models.Model):
    """One purchasable option: colour and/or size plus any other options (storage, model, package...)."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.ForeignKey(Size, null=True, blank=True, on_delete=models.PROTECT)
    color = models.ForeignKey(Color, null=True, blank=True, on_delete=models.PROTECT, verbose_name="colour")
    # Other options as an ordered list of [name, value] pairs, e.g. [["Storage", "128 GB"], ["Model", "Pro"]].
    attributes = models.JSONField("other options", default=list, blank=True)
    options_key = models.CharField(max_length=300, blank=True, editable=False)
    own_sku = models.CharField("SKU", max_length=60, blank=True,
                               help_text="Leave empty to build it from the product SKU and the options.")
    price_adjustment = models.DecimalField(
        "price difference (BDT)", max_digits=10, decimal_places=2, default=Decimal("0"),
        help_text="Added to the product's price for every quantity tier; negative to make this option cheaper.")
    image = models.ForeignKey("ProductImage", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+", verbose_name="photo",
                              help_text="The product photo shown when a buyer picks this option.")
    barcode = models.CharField(max_length=40, blank=True, db_index=True)

    class Meta:
        ordering = ["color__name", "size__order", "options_key", "id"]
        # Four rules because databases treat empty values as different from each other.
        constraints = [
            models.UniqueConstraint(fields=["product", "size", "color", "options_key"], name="unique_variant"),
            models.UniqueConstraint(fields=["product", "size", "options_key"], condition=Q(color=None),
                                    name="unique_size_only"),
            models.UniqueConstraint(fields=["product", "color", "options_key"], condition=Q(size=None),
                                    name="unique_color_only"),
            models.UniqueConstraint(fields=["product", "options_key"], condition=Q(size=None, color=None),
                                    name="unique_plain"),
        ]

    def __str__(self):
        return f"{self.product.name} ({self.label})" if self.label else self.product.name

    def save(self, *args, **kwargs):
        self.attributes = clean_attributes(self.attributes)
        self.options_key = " / ".join(f"{n}: {v}" for n, v in self.attributes).lower()[:300]
        super().save(*args, **kwargs)
        Inventory.objects.get_or_create(variant=self)

    @property
    def options(self):
        """[(name, value)] with colour first, then size, then the other options."""
        rows = [("Colour", self.color.name)] if self.color_id else []
        if self.size_id:
            rows.append(("Size", self.size.name))
        return rows + [tuple(pair) for pair in clean_attributes(self.attributes)]

    @property
    def label(self):
        return " / ".join(value for _, value in self.options)

    @property
    def sku(self):
        if self.own_sku:
            return self.own_sku
        parts = [self.product.sku] + [slugify(value).upper() for _, value in self.options]
        return "-".join(p for p in parts if p)

    def unit_price(self, quantity):
        """The product's tier price for `quantity` plus this option's price difference (never below 0.01)."""
        return max(Decimal("0.01"), self.product.unit_price(quantity) + self.price_adjustment)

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
    seo_title = models.CharField("search engine title", max_length=70, blank=True,
                                 help_text="Shown in Google and the browser tab. Empty: the name and the shop name.")
    seo_description = models.CharField("search engine description", max_length=160, blank=True,
                                       help_text="Shown under the title in Google. Empty: the description above.")
    image = SafeImageField(upload_to="collections", blank=True)
    products = models.ManyToManyField(Product, blank=True, related_name="collections")
    categories = models.ManyToManyField(Category, blank=True, related_name="collections", help_text=(
        "Every product in these categories belongs to the collection too, now and later."))
    is_featured = models.BooleanField("show on homepage", default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("catalog:collection", args=[self.slug])

    def visible_products(self):
        """Published products ticked one by one, or in one of the collection's categories."""
        wanted = self.categories.values("pk")
        return Product.objects.visible().filter(
            Q(pk__in=self.products.values("pk")) | Q(category__in=wanted) | Q(category__parent__in=wanted))


def completed_purchases():
    """Order lines that count as a genuine purchase: delivered, kept (not cancelled, returned or refunded)."""
    from apps.orders.models import Order, OrderItem
    return OrderItem.objects.filter(order__status=Order.Status.DELIVERED, returned_quantity__lt=F("quantity"))


class ReviewQuerySet(models.QuerySet):
    def with_purchase(self):
        """Adds .verified: does the reviewer have a completed purchase of this very product?"""
        return self.annotate(verified=Exists(completed_purchases().filter(
            product=OuterRef("product"), order__user=OuterRef("user"))))

    def genuine(self):
        """What the shop shows and counts: approved by staff and tied to a completed purchase."""
        return self.with_purchase().filter(is_approved=True, verified=True)


class Review(models.Model):
    """Only customers with a delivered order may review; staff approve before publishing."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    title = models.CharField(max_length=100, blank=True)
    body = models.TextField("review", max_length=2000)
    is_approved = models.BooleanField("approved", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = ReviewQuerySet.as_manager()

    class Meta:
        ordering = ["is_approved", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["product", "user"], name="one_review_per_customer")]

    def __str__(self):
        return f"{self.rating}/5 for {self.product}"


class ProductSpec(models.Model):
    """One row of the specifications table, e.g. Battery capacity: 5000 mAh."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="specs")
    group = models.CharField(max_length=40, blank=True, help_text="Optional heading, e.g. Battery or Display.")
    name = models.CharField(max_length=60)
    value = models.CharField(max_length=200)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "specification"

    def __str__(self):
        return f"{self.name}: {self.value}"


def validate_document(f):
    """A PDF (checked by its header) or a real image, up to 10 MB."""
    if getattr(f, "_committed", False):
        return
    if f.size > 10 * 1024 * 1024:
        raise ValidationError("The document is too large (maximum 10 MB).")
    f.seek(0)
    head = f.read(5)
    f.seek(0)
    if head != b"%PDF-":
        validate_image(f)


class ProductCertificate(models.Model):
    """A certification the store states the product has (CE, FCC, RoHS...). Shown as stated by the store;
    "checked" is set only by staff who have seen the certificate document."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="certificates")
    name = models.CharField(max_length=40, help_text="e.g. CE, FCC, RoHS, UL, BSTI.")
    number = models.CharField("certificate number", max_length=80, blank=True)
    issued_by = models.CharField(max_length=100, blank=True)
    document = models.FileField(upload_to="certificates", blank=True,
                                validators=[FileExtensionValidator(["pdf", "jpg", "jpeg", "png", "webp"]),
                                            validate_document],
                                help_text="Optional copy for buyers to read (PDF or photo, up to 10 MB).")
    is_checked = models.BooleanField("document checked by staff", default=False)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "certification"

    def __str__(self):
        return self.name


class ShippingOption(models.Model):
    """A way the store can ship this product, with its delivery time after dispatch."""
    class Method(models.TextChoices):
        LOCAL = "local", "Local courier"
        EXPRESS = "express", "International express"
        AIR = "air", "Air freight"
        SEA = "sea", "Sea freight"
        LAND = "land", "Land freight"
        PICKUP = "pickup", "Collect from warehouse"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="shipping_options")
    method = models.CharField(max_length=10, choices=Method)
    days_min = models.PositiveSmallIntegerField("delivery from (days)", validators=[MaxValueValidator(180)])
    days_max = models.PositiveSmallIntegerField("delivery up to (days)", validators=[MaxValueValidator(180)])
    cost = models.DecimalField("cost (BDT)", max_digits=10, decimal_places=2, null=True, blank=True,
                               validators=[MinValueValidator(Decimal("0"))],
                               help_text="Leave empty when the cost is quoted per order.")
    note = models.CharField(max_length=120, blank=True, help_text="e.g. per carton, door to door, Dhaka only.")

    class Meta:
        ordering = ["days_min", "id"]

    def __str__(self):
        return f"{self.get_method_display()} ({self.days_min}-{self.days_max} days)"

    def clean(self):
        if self.days_min is not None and self.days_max is not None and self.days_max < self.days_min:
            raise ValidationError({"days_max": "Must be the same as or more than the first number."})

    @property
    def window(self):
        return self.product.delivery_window(self.days_min, self.days_max)
