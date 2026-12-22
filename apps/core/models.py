from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from .fields import SafeImageField


def validate_link(value):
    internal = value.startswith("/") and not value.startswith("//")
    if not internal and not value.startswith("https://"):
        raise ValidationError("Use a page on this site such as /shop/women/ or a full https:// link.")


class BannerQuerySet(models.QuerySet):
    def live(self, now=None):
        """Visible and inside its schedule (an empty start or end means no limit)."""
        from django.utils import timezone
        now = now or timezone.now()
        return (self.filter(is_active=True)
                .filter(models.Q(starts_at__isnull=True) | models.Q(starts_at__lte=now))
                .filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now)))


class Banner(models.Model):
    class Placement(models.TextChoices):
        HERO = "hero", "Homepage hero slide"
        EDITORIAL = "editorial", "Homepage editorial panel (tall photo, shown in pairs)"
        PROMO = "promo", "Homepage seasonal banner"

    class Tone(models.TextChoices):
        DARK = "dark", "Dark text (for light photos)"
        LIGHT = "light", "Light text (for dark photos)"
        NONE = "none", "No text (the picture already has its own words)"

    placement = models.CharField(max_length=10, choices=Placement, default=Placement.HERO)
    eyebrow = models.CharField("small text above title", max_length=60, blank=True)
    title = models.CharField("headline", max_length=80)
    tab_label = models.CharField("short name for phones", max_length=16, blank=True, help_text=(
        "Hero slides: the tab under the slider on phones, e.g. Men. Empty: the headline."))
    subtitle = models.CharField("description", max_length=200, blank=True)
    button_text = models.CharField("button label", max_length=30, default="Shop now")
    link = models.CharField(max_length=200, default="/new-arrivals/", validators=[validate_link])
    image = SafeImageField("background picture", upload_to="banners", help_text=(
        "Hero slides: wide background, 2160 x 720 (3:1), with the main subject on the right. "
        "Editorial panels: tall photo (1200 x 1500)."))
    mobile_image = SafeImageField("background picture for phones", upload_to="banners", blank=True, help_text=(
        "Optional, hero slides only: 1000 x 1200. Empty: the background picture is used."))
    product_image = SafeImageField("product picture", upload_to="banners", blank=True, help_text=(
        "Optional, hero slides only: shoes cut out on a transparent background (PNG or WebP, about 1400 x 620). "
        "It slides in on top of the background."))
    text_tone = models.CharField("text on the picture", max_length=5, choices=Tone, default=Tone.DARK)
    is_active = models.BooleanField("visible", default=True)
    order = models.PositiveSmallIntegerField(default=0, help_text="Lower numbers show first.")
    starts_at = models.DateTimeField("show from", null=True, blank=True, help_text="Empty: straight away.")
    ends_at = models.DateTimeField("show until", null=True, blank=True, help_text="Empty: until you switch it off.")
    setup_key = models.SlugField(max_length=40, blank=True, editable=False)  # set by the hero_campaigns command

    objects = BannerQuerySet.as_manager()

    class Meta:
        ordering = ["placement", "order", "id"]

    def __str__(self):
        return self.title


class RailQuerySet(models.QuerySet):
    def live(self, now=None):
        """Switched on and inside its schedule (an empty start or end means no limit)."""
        from django.utils import timezone
        now = now or timezone.now()
        return (self.filter(is_active=True)
                .filter(models.Q(starts_at__isnull=True) | models.Q(starts_at__lte=now))
                .filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now)))


class ProductRail(models.Model):
    """A homepage campaign shown as garments hanging on a clothing rail."""

    class Wall(models.TextChoices):
        STONE = "stone", "Studio grey"
        IVORY = "ivory", "Warm ivory"
        SAGE = "sage", "Soft sage"
        NIGHT = "night", "Night (dark)"

    name = models.CharField("campaign name", max_length=40, help_text="Shown on the tab, e.g. New Arrivals.")
    eyebrow = models.CharField("small text above the title", max_length=60, blank=True)
    title = models.CharField(max_length=80)
    subtitle = models.CharField(max_length=200, blank=True)
    button_text = models.CharField(max_length=30, default="Shop the collection")
    link = models.CharField(max_length=200, default="/new-arrivals/", validators=[validate_link])
    wall = models.CharField("wall colour", max_length=8, choices=Wall, default=Wall.STONE)
    background = SafeImageField("background photo", upload_to="rails", blank=True,
                                help_text="Optional wide photo behind the rail (2400 x 1200). Leave empty for a plain studio wall.")
    background_mobile = SafeImageField("background photo for phones", upload_to="rails", blank=True,
                                       help_text="Optional tall photo (1080 x 1600). Phones use the wide photo when empty.")
    is_active = models.BooleanField("visible", default=True)
    starts_at = models.DateTimeField("show from", null=True, blank=True)
    ends_at = models.DateTimeField("show until", null=True, blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    objects = RailQuerySet.as_manager()

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "The end must be after the start."})


class RailItem(models.Model):
    """One product hanging on a rail."""
    rail = models.ForeignKey(ProductRail, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="rail_items")
    cutout = SafeImageField("cut-out photo", upload_to="rails", blank=True,
                            help_text="The garment alone on a transparent background (PNG or WebP, about 1000 x 1300), "
                                      "ideally on a hanger. Without it the product's first photo is used.")
    note = models.CharField("short description", max_length=160, blank=True,
                            help_text="Shown when the piece is opened. Empty: the start of the product description.")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.UniqueConstraint(fields=["rail", "product"], name="unique_rail_product")]

    def __str__(self):
        return f"{self.rail} · {self.product}"


class GalleryImage(models.Model):
    """Homepage Instagram-style gallery."""
    image = SafeImageField(upload_to="gallery")
    alt_text = models.CharField("description", max_length=120)
    link = models.CharField(max_length=200, blank=True, validators=[validate_link])
    is_active = models.BooleanField("visible", default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.alt_text


class NewsletterSubscriber(models.Model):
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.email


class ContactMessage(models.Model):
    name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    subject = models.CharField(max_length=150)
    message = models.TextField(max_length=3000)
    is_handled = models.BooleanField("handled", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_handled", "-created_at"]

    def __str__(self):
        return f"{self.subject} ({self.name})"


hex_color = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a colour code like #123C31.")


def validate_https(value):
    if value and not value.startswith("https://"):
        raise ValidationError("Use a full link starting with https://")


class SiteSettings(models.Model):
    """The store's editable identity and rules. One row; read it through apps.core.site.site()."""
    # Brand
    brand_name = models.CharField(max_length=60)
    slogan = models.CharField(max_length=120, blank=True)
    description = models.CharField("shop description", max_length=300, blank=True,
                                   help_text="Shown by search engines and when links are shared.")
    logo = SafeImageField(upload_to="brand", blank=True, help_text="PNG, JPG or WebP. Leave empty to show the name as text.")
    favicon = SafeImageField("browser tab icon", upload_to="brand", blank=True, help_text="A square image, at least 64 x 64.")
    order_prefix = models.CharField(max_length=5, validators=[RegexValidator(r"^[A-Z]{1,5}$", "Use 1 to 5 capital letters.")],
                                    help_text="Start of new order numbers, e.g. FS.")
    # Colours
    color_brand = models.CharField("main colour", max_length=7, validators=[hex_color])
    color_ink = models.CharField("heading colour", max_length=7, validators=[hex_color])
    color_ivory = models.CharField("page background", max_length=7, validators=[hex_color])
    color_beige = models.CharField("soft background", max_length=7, validators=[hex_color])
    color_sand = models.CharField("border colour", max_length=7, validators=[hex_color])
    color_gold = models.CharField("accent colour", max_length=7, validators=[hex_color])
    color_gold_dark = models.CharField("accent text colour", max_length=7, validators=[hex_color])
    color_text = models.CharField("text colour", max_length=7, validators=[hex_color])
    color_muted = models.CharField("quiet text colour", max_length=7, validators=[hex_color])
    # Text on the storefront
    announcements = models.TextField("announcement bar", blank=True, help_text="One message per line.")
    footer_text = models.CharField(max_length=250, blank=True, help_text="Short line under the logo in the footer.")
    home_sections = models.JSONField("homepage sections", default=list, blank=True,
                                     help_text="Order and visibility of homepage sections (Dashboard > Homepage).")
    # Contact and social
    contact_phone = models.CharField("phone", max_length=40, blank=True)
    contact_email = models.EmailField("email", blank=True)
    contact_address = models.CharField("address", max_length=200, blank=True)
    contact_hours = models.CharField("opening hours", max_length=100, blank=True)
    facebook = models.CharField(max_length=200, blank=True, validators=[validate_https])
    instagram = models.CharField(max_length=200, blank=True, validators=[validate_https])
    youtube = models.CharField(max_length=200, blank=True, validators=[validate_https])
    tiktok = models.CharField(max_length=200, blank=True, validators=[validate_https])
    whatsapp = models.CharField(max_length=200, blank=True, validators=[validate_https],
                                help_text="e.g. https://wa.me/8801XXXXXXXXX")
    # Homepage
    hero_autoplay = models.BooleanField("hero slider moves on by itself", default=True, help_text=(
        "About every 5 seconds. It waits while the pointer or keyboard focus is on the slider, and never moves for visitors who ask their device for less motion."))
    app_store_url = models.CharField("App Store link", max_length=200, blank=True, validators=[validate_https],
                                     help_text="Only if the shop has its own iPhone app. Empty: no app area in the footer.")
    play_store_url = models.CharField("Google Play link", max_length=200, blank=True, validators=[validate_https],
                                      help_text="Only if the shop has its own Android app.")
    # Search engines
    seo_title = models.CharField("homepage title", max_length=70, blank=True)
    seo_description = models.CharField("homepage description", max_length=160, blank=True)
    share_image = SafeImageField(upload_to="brand", blank=True, help_text="Picture shown when the shop is shared (1200 x 630).")
    # Delivery and returns
    delivery_inside_dhaka = models.PositiveIntegerField("delivery inside Dhaka (BDT)")
    delivery_outside_dhaka = models.PositiveIntegerField("delivery outside Dhaka (BDT)")
    free_delivery_over = models.PositiveIntegerField("free delivery from (BDT)", help_text="0 means never free.")
    inside_dhaka_days = models.CharField(max_length=40)
    outside_dhaka_days = models.CharField(max_length=40)
    return_days = models.PositiveSmallIntegerField(default=7)
    unpaid_order_minutes = models.PositiveSmallIntegerField(
        default=60, help_text="Unpaid bKash/Nagad orders are cancelled after this time.")
    # Customers
    vip_spend = models.PositiveIntegerField("VIP from lifetime spend (BDT)", default=20000)
    # Tracking (scripts load only when filled in)
    facebook_pixel_id = models.CharField(max_length=20, blank=True, validators=[
        RegexValidator(r"^\d{10,20}$", "The Pixel ID is a long number.")])
    google_analytics_id = models.CharField(max_length=20, blank=True, validators=[
        RegexValidator(r"^G-[A-Z0-9]{4,15}$", "Use the measurement ID, e.g. G-ABC123XYZ.")])
    # Text messages to customers (needs an SMS account in .env)
    sms_order_placed = models.BooleanField("SMS when an order is placed", default=False)
    sms_order_shipped = models.BooleanField("SMS when an order is shipped", default=False)
    sms_order_delivered = models.BooleanField("SMS when an order is delivered", default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "store settings"

    def __str__(self):
        return "Store settings"


class Page(models.Model):
    """Editable policy pages. Plain text: blank lines make paragraphs, '## ' starts a heading, '- ' a list item."""
    class Slug(models.TextChoices):
        ABOUT = "about", "About us"
        PRIVACY = "privacy", "Privacy policy"
        RETURNS = "returns", "Returns and refunds"
        DELIVERY = "delivery", "Delivery information"
        TERMS = "terms", "Terms and conditions"

    slug = models.CharField("page", max_length=20, choices=Slug, unique=True)
    title = models.CharField(max_length=100)
    body = models.TextField(max_length=30000)
    is_published = models.BooleanField("published", default=True,
                                       help_text="Unpublished pages show the built-in text instead.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return self.title


INTERVAL_HELP = "How long each picture or card stays before the next one, in seconds (2 to 30)."


def validate_interval(value):
    if not 2 <= value <= 30:
        raise ValidationError("Use a number of seconds from 2 to 30.")


class Showcase(models.Model):
    """A Shop Collections tile on the homepage (Banners & Sliders > Shop Collections), one per footwear department.
    Its photos take turns by themselves. With no photo of its own, the tile shows its department's newest products."""
    key = models.SlugField("department", max_length=40, unique=True, help_text=(
        "The footwear department this tile belongs to, e.g. sneakers, men or women."))
    title = models.CharField(max_length=60)
    subtitle = models.CharField("line under the title", max_length=90, blank=True)
    button_text = models.CharField("button label", max_length=30, blank=True, help_text="Empty: Shop and the department name.")
    link = models.CharField(max_length=200, blank=True, validators=[validate_link],
                            help_text="Empty: the department's page.")
    dark = models.BooleanField("dark tile", default=False, help_text="Light text on a charcoal tile.")
    interval = models.PositiveSmallIntegerField("seconds per photo", default=5, validators=[validate_interval],
                                                help_text=INTERVAL_HELP)
    is_active = models.BooleanField("visible", default=True)
    order = models.PositiveSmallIntegerField(default=0, help_text="Lower numbers show first.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "Shop Collections tile"

    def __str__(self):
        return self.title


class ShowcasePhoto(models.Model):
    showcase = models.ForeignKey(Showcase, on_delete=models.CASCADE, related_name="photos")
    image = SafeImageField("photo", upload_to="showcases", help_text="Square works best, at least 700 x 700.")
    alt = models.CharField("description", max_length=120, blank=True,
                           help_text="What the photo shows, for screen readers. Empty: the tile is described by its title.")
    is_active = models.BooleanField("visible", default=True, help_text="Hidden photos show only in the staff preview.")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.alt or f"Photo {self.pk}"


class ProductRow(models.Model):
    """A homepage product slider (New Arrivals, Offers): which eligible products it shows, in which order, and how fast
    it moves. Eligibility stays with the catalogue and sale rules; staff only choose among the eligible products."""
    class Key(models.TextChoices):
        NEW = "shop_new", "New Arrivals"
        DEALS = "shop_deals", "Offers"

    class Mode(models.TextChoices):
        AUTO = "auto", "Automatic: every eligible product, by slider position then newest"
        CHOSEN = "chosen", "Chosen: only the products picked below, in this order"

    key = models.CharField(max_length=20, choices=Key, unique=True)
    mode = models.CharField("which products", max_length=10, choices=Mode, default=Mode.AUTO)
    autoplay = models.BooleanField("moves by itself", default=True)
    interval = models.PositiveSmallIntegerField("seconds per card", default=5, validators=[validate_interval],
                                                help_text=INTERVAL_HELP)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return self.get_key_display()


class ProductRowItem(models.Model):
    row = models.ForeignKey(ProductRow, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.UniqueConstraint(fields=["row", "product"], name="one_product_per_row")]


def validate_page_path(value):
    if not value.startswith("/") or value.startswith("//") or "?" in value or "#" in value or not value.endswith("/"):
        raise ValidationError("Use a page address on this site that starts and ends with /, such as /about/.")


class SeoPage(models.Model):
    """The search engine title and description of a fixed page of the shop (About, Delivery, New Arrivals...),
    edited in Dashboard > SEO > Page titles. Empty fields keep the page's own text. Products, categories,
    collections and the homepage keep their text on their own record and in Store settings."""
    path = models.CharField("page address", max_length=120, unique=True, validators=[validate_page_path],
                            help_text="The address of the page on this site, e.g. /about/.")
    name = models.CharField("page", max_length=60, blank=True)
    title = models.CharField("search engine title", max_length=70, blank=True,
                             help_text="Shown in Google and the browser tab, up to 70 characters. Empty: automatic.")
    description = models.CharField("search engine description", max_length=160, blank=True,
                                   help_text="Shown under the title in Google, up to 160 characters. Empty: automatic.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["path"]
        verbose_name = "page title"

    def __str__(self):
        return self.name or self.path
