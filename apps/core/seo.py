"""Search engines: which address may be indexed, canonical links, page titles staff wrote, the sitemap and the
product structured data (schema.org Product with the price and stock the shopper sees).

Only the shop's own domain (SITE_URL and CUSTOM_DOMAINS) is offered to search engines. A preview website
(PREVIEW_MODE), any *.onrender.com address and any other host are kept out: robots.txt disallows everything,
every page carries "noindex", and the sitemap is not served. This computer (localhost, 127.0.0.1) is treated
like the real shop so the pages can be checked before going live.
"""
import json
from decimal import Decimal
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from apps.marketing.traffic import bare_host, is_local

PAGES_KEY = "seo-pages"
NEVER_INDEXED = (".onrender.com",)  # the Render trial preview, whatever PREVIEW_MODE says
PRIVATE = ("/dashboard/", "/admin/", "/account/", "/order/", "/cart/", "/checkout/", "/payments/", "/api/",
           "/wishlist/", "/track-order/", "/search/", "/rail/")


def own_hosts():
    hosts = {bare_host(settings.SITE_URL), *(bare_host(h) for h in settings.CUSTOM_DOMAINS)}
    return {h for h in hosts if h}


def indexable_host(host):
    host = bare_host(host)
    if settings.PREVIEW_MODE or host.endswith(NEVER_INDEXED):
        return False
    return host in own_hosts() or is_local(host) or host == "testserver"


def indexable(request):
    """May search engines list this page? Never on a preview or a foreign host, never a private area."""
    try:
        host = request.get_host()
    except Exception:  # a host Django refuses is never indexable
        return False
    return indexable_host(host) and not request.path.startswith(PRIVATE)


def canonical_url(request):
    """The page on the shop's own domain, without filters, sorting or tracking parameters."""
    return f"{settings.SITE_URL}{request.path}"


def page_meta(path):
    """{"title", "description"} that staff wrote for this fixed page, or None."""
    pages = cache.get(PAGES_KEY)
    if pages is None:
        from .models import SeoPage
        pages = {p.path: {"title": p.title, "description": p.description}
                 for p in SeoPage.objects.exclude(title="", description="")}
        cache.set(PAGES_KEY, pages, 3600)
    return pages.get(path)


def clear_pages(**kwargs):
    cache.delete(PAGES_KEY)


# ---------- Product structured data ----------

def absolute(url):
    return url if url.startswith(("http://", "https://")) else f"{settings.SITE_URL}{url}"


def offer_end(product):
    """When the running sale that set this product's price ends, if a sale set it."""
    from apps.marketing.models import Promotion, PromotionItem
    if product.discount_price is None:
        return None
    item = (PromotionItem.objects.filter(product=product, promotion__status=Promotion.Status.RUNNING,
                                         applied_price=product.discount_price)
            .select_related("promotion").order_by("promotion__ends_at").first())
    return item.promotion.ends_at if item else None


def money(value):
    return f"{Decimal(value).quantize(Decimal('0.01'))}"


def product_data(product, rating=None):
    """schema.org Product for the product page: the price shown on the page (the offer price while one applies) in
    BDT, and InStock only while an option can really be bought."""
    images = [absolute(p.image.url) for p in product.gallery if p.image][:8]
    stock = product.stock
    offer = {
        "@type": "Offer",
        "url": absolute(product.get_absolute_url()),
        "priceCurrency": "BDT",
        "price": money(product.current_price),
        "availability": "https://schema.org/InStock" if stock > 0 else "https://schema.org/OutOfStock",
        "itemCondition": "https://schema.org/NewCondition",
        "seller": {"@type": "Organization", "name": _brand_name()},
    }
    if ends := offer_end(product):
        offer["priceValidUntil"] = timezone.localtime(ends).date().isoformat()
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product.name,
        "sku": product.sku,
        "url": absolute(product.get_absolute_url()),
        "offers": offer,
    }
    if images:
        data["image"] = images
    description = product.seo_description or product.description
    if description:
        data["description"] = description[:500]
    if product.brand_id:
        data["brand"] = {"@type": "Brand", "name": product.brand.name}
    if product.category_id:
        data["category"] = product.category.name
    if rating and rating.get("count"):  # only real, published reviews, as shown on the page
        data["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": f"{rating['average']:.1f}",
                                   "reviewCount": rating["count"], "bestRating": "5", "worstRating": "1"}
    return data


def _brand_name():
    from .site import site
    return site()["BRAND"]["name"]


def json_ld(data):
    """A <script type="application/ld+json"> block, safe inside HTML (no "</script>" can end it early)."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/ld+json">{text}</script>'


# ---------- Sitemap ----------

class OwnDomainSitemap(Sitemap):
    """Every address in the sitemap is on the shop's own domain (SITE_URL), whichever host was asked."""

    def get_domain(self, site=None):
        return urlparse(settings.SITE_URL).netloc

    def get_protocol(self, protocol=None):
        return "https" if settings.SITE_URL.startswith("https://") else "http"


class ProductSitemap(OwnDomainSitemap):
    changefreq = "weekly"
    priority = 0.8

    def items(self):
        from apps.catalog.models import Product
        return Product.objects.visible().order_by("pk")

    def lastmod(self, item):
        return item.updated_at


class CategorySitemap(OwnDomainSitemap):
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        from apps.catalog.models import Category, Product
        with_products = Product.objects.visible().values("category__parent", "category")
        ids = {pk for row in with_products for pk in row.values() if pk}
        return Category.objects.filter(parent=None, is_active=True, pk__in=ids).order_by("pk")


class CollectionSitemap(OwnDomainSitemap):
    changefreq = "weekly"
    priority = 0.6

    def items(self):
        from apps.catalog.models import Collection
        return [c for c in Collection.objects.order_by("pk") if c.visible_products().exists()]


class PageSitemap(OwnDomainSitemap):
    changefreq = "weekly"
    NAMES = ["core:home", "catalog:new", "catalog:sale", "core:about", "core:contact", "core:delivery",
             "core:returns", "core:privacy", "core:terms", "core:size_guide", "core:help"]

    def items(self):
        return self.NAMES

    def location(self, item):
        return reverse(item)

    def priority(self, item):
        return 1.0 if item == "core:home" else 0.5


SITEMAPS = {"pages": PageSitemap, "categories": CategorySitemap, "collections": CollectionSitemap,
            "products": ProductSitemap}
