from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Collection, Product, SizeChart
from apps.catalog.views import SORTS, with_popularity
from apps.marketing import popup as offer_popup

from .forms import ContactForm, NewsletterForm
from . import rails
from .models import Banner, GalleryImage, NewsletterSubscriber, Page, ProductRail, RailItem
from .ratelimit import ratelimit
from .site import site


def home(request):
    """Only the sections switched on in Dashboard > Homepage are queried and shown.
    ?preview=1 (staff who may manage banners): the staff preview of Banners & Sliders, which may be shown in a frame on
    this site, is never cached, and also shows hidden and scheduled slides; &popup=0 leaves the offer popup out."""
    preview = request.GET.get("preview") == "1" and can_preview(request.user)
    request.slider_preview = preview
    request.allow_same_origin_frame = preview  # the hub shows the preview in a frame; nothing else may be framed
    response = home_page(request, preview)
    if preview:
        from django.utils.cache import add_never_cache_headers
        response["X-Frame-Options"] = "SAMEORIGIN"
        add_never_cache_headers(response)
    return response


def home_page(request, preview):
    on = set(site()["HOME_SECTIONS"])
    products = Product.objects.visible().for_cards()
    banners = list(Banner.objects.filter(is_active=True)) if on & {"hero", "stories", "promo", "market_categories"} else []
    place = Banner.Placement
    collections = Collection.objects.filter(is_featured=True)[:3] if on & {"collections", "band"} else []
    return render(request, "core/home.html", {
        "slides": [b for b in banners if b.placement == place.HERO],
        "panels": [b for b in banners if b.placement == place.EDITORIAL][:2],
        "promo": next((b for b in banners if b.placement == place.PROMO), None),
        "trending": Category.objects.filter(is_trending=True, is_active=True).exclude(image="").select_related("parent")[:12]
        if "trending" in on else [],
        "new_arrivals": products.filter(is_new_arrival=True)[:40] if "new_arrivals" in on else [],
        "popular": with_popularity(products).order_by(*SORTS["popular"][1])[:10] if "popular" in on else [],
        "on_sale": products.on_sale()[:10] if "sale" in on else [],
        "best_sellers": products.filter(is_bestseller=True)[:8] if "best_sellers" in on else [],
        "collections": collections,
        "gallery": GalleryImage.objects.filter(is_active=True)[:6] if "gallery" in on else [],
        "rails": rails.live() if "rail" in on else [],
        # the Special Offer popup; empty when no offer qualifies
        "offer_slides": [] if preview and request.GET.get("popup") == "0" else offer_popup.slides(),
        "slider_preview": preview,
        **market_sections(request, on, banners),
    })


def market_sections(request, on, banners):
    """Data for the marketplace sections that are switched on."""
    from apps.marketplace import selectors
    data = store_sections(request, on)
    if "market_categories" in on:
        data["recent"] = selectors.recently_viewed(request, only_gadgets=True)
        data["market_promo"] = next((b for b in banners if b.placement == Banner.Placement.PROMO), None)
    if "market_grid" in on:
        data["grid"] = selectors.grid_page(1)
    data["rows"] = selectors.home_rows(on)
    return data


def store_sections(request, on):
    """The store homepage: banner slider, footwear rows, offers and the catalogue. Empty parts are left out."""
    from apps.marketing.services import catch_up
    from apps.marketplace import selectors
    from apps.marketplace.menu import category_menu
    catch_up()
    data = {}
    preview = getattr(request, "slider_preview", False)
    if "shop_hero" in on:
        data["hero_slides"] = hero_slides(preview)
    if "shop_shortcuts" in on:
        data["shortcuts"] = selectors.shortcuts(site())
    if "shop_sizes" in on:
        data["shop_sizes"] = selectors.shop_sizes()
    if "shop_gender" in on:
        data["collections"] = selectors.collections(category_menu()["tree"], preview)
    if "shop_deals" in on:
        data["deals"] = selectors.deals()
    if "shop_catalogue" in on:
        data["catalogue"] = selectors.grid_page(1)
    data["shoes"] = selectors.shoe_rows(request, on)
    if data.get("deals"):
        data["shoes"]["shop_deals"] = selectors.shoe_row("shop_deals", "Offers", reverse("catalog:sale"), data["deals"])
    for key in ("shop_new", "shop_deals"):  # the pace staff set for each row in Banners & Sliders
        if data["shoes"].get(key):
            data["shoes"][key]["pace"] = selectors.row_pace(selectors.row_settings(key))
    if request.user.is_staff:
        data["missing"] = missing_content(on, data)
    return data


def hero_slides(preview=False):
    """The homepage hero slides in the staff's order. The staff preview also shows hidden and scheduled slides (not ended
    ones), each marked with why shoppers do not see it yet."""
    from django.utils import timezone
    slides = Banner.objects.filter(placement=Banner.Placement.HERO)
    if not preview:
        return list(slides.live())
    now = timezone.now()
    found = list(slides.exclude(ends_at__lte=now))
    for b in found:
        b.draft = ("Hidden" if not b.is_active else
                   f"Starts {timezone.localtime(b.starts_at):%d %b, %H:%M}" if b.starts_at and b.starts_at > now else "")
    return found


def missing_content(on, data):
    """Staff only: what the homepage is waiting for, with the place in the dashboard to add it."""
    from apps.marketplace.menu import category_menu
    missing = []
    if "shop_hero" in on and not data.get("hero_slides"):
        missing.append(("No promotional banner is live, so the banner slider is hidden.",
                        reverse("dashboard:crud_new", args=["banners"]), "Add a banner"))
    if not Product.objects.visible().exists():
        missing.append(("No product is published, so the deals and catalogue are hidden.",
                        reverse("dashboard:products_import"), "Import products"))
    unpictured = [c["name"] for t in category_menu()["tree"] for c in (t["children"] or [t]) if not c["image"]]
    if "shop_categories" in on and unpictured:
        missing.append((f"Categories without a photo are left out of Shop by Category: {', '.join(unpictured)}.",
                        reverse("dashboard:crud", args=["categories"]), "Add photos"))
    return missing


def rail_piece(request, pk):
    """The opened piece of a rail: name, price, sizes in stock and the add-to-bag form."""
    from apps.catalog.views import product_context
    item = get_object_or_404(RailItem.objects.select_related("rail"), pk=pk)
    if not (ProductRail.objects.live().filter(pk=item.rail_id).exists() or can_preview(request.user)):
        raise Http404
    product = get_object_or_404(Product.objects.visible().for_cards(), pk=item.product_id)
    siblings = list(item.rail.items.values_list("pk", flat=True))
    return render(request, "core/_rail_piece.html", {
        **product_context(product), "item": item, "position": siblings.index(item.pk) + 1, "total": len(siblings)})


def can_preview(user):
    return user.is_authenticated and user.is_staff and user.has_perm("core.view_banner")


def rail_preview(request, pk):
    """Staff see a rail exactly as the shop will, even before it is switched on or scheduled."""
    if not can_preview(request.user):
        raise Http404
    get_object_or_404(ProductRail, pk=pk)
    return render(request, "core/rail_preview.html", {"rails": rails.one(pk), "rail_pk": pk})


@ratelimit("contact", 5, 3600)
def contact(request):
    form = ContactForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Thank you. We have received your message and will reply soon.")
        return redirect("core:contact")
    return render(request, "core/contact.html", {"form": form})


@require_POST
@ratelimit("newsletter", 10, 3600)
def newsletter(request):
    form = NewsletterForm(request.POST)
    if form.is_valid():
        NewsletterSubscriber.objects.get_or_create(email=form.cleaned_data["email"].lower())
        messages.success(request, "Thank you for subscribing.")
    else:
        messages.error(request, "Please enter a valid email address.")
    return redirect("core:home")


def robots(request):
    """The real shop: private areas closed, the sitemap on the shop's own domain. A preview website, any
    *.onrender.com address or another host: everything closed (apps/core/seo.py)."""
    from . import seo
    if not seo.indexable(request):
        return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
    lines = ["User-agent: *", *(f"Disallow: {path}" for path in seo.PRIVATE), "",
             f"Sitemap: {settings.SITE_URL}/sitemap.xml"]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")


def sitemap(request):
    """sitemap.xml: published products, departments with products, collections and the fixed pages, always with
    the shop's own domain. Not served where the site must stay out of search engines."""
    from django.contrib.sitemaps.views import sitemap as django_sitemap
    from . import seo
    if not seo.indexable(request):
        raise Http404
    return django_sitemap(request, sitemaps=seo.SITEMAPS)


def size_guide(request):
    """The general guide, then every size guide supplied for a brand."""
    charts = SizeChart.objects.filter(is_active=True).select_related("brand", "department")
    return render(request, "core/size_guide.html", {
        "general": [c for c in charts if c.is_general], "brand_charts": [c for c in charts if c.brand_id and not c.is_general]})


def page(request, slug):
    """An owner-edited page from the dashboard, or the built-in text until one is published."""
    custom = Page.objects.filter(slug=slug, is_published=True).first()
    if custom:
        return render(request, "core/page.html", {"page": custom})
    return render(request, f"core/{slug}.html")
