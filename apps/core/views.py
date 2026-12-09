from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Collection, Product
from apps.catalog.views import SORTS, with_popularity

from .forms import ContactForm, NewsletterForm
from .models import Banner, GalleryImage, NewsletterSubscriber, Page
from .ratelimit import ratelimit


def home(request):
    products = Product.objects.visible().for_cards()
    banners = Banner.objects.filter(is_active=True)
    place = Banner.Placement
    return render(request, "core/home.html", {
        "slides": [b for b in banners if b.placement == place.HERO],
        "panels": [b for b in banners if b.placement == place.EDITORIAL][:2],
        "promo": next((b for b in banners if b.placement == place.PROMO), None),
        "trending": Category.objects.filter(is_trending=True, is_active=True).exclude(image="").select_related("parent")[:12],
        "new_arrivals": products.filter(is_new_arrival=True)[:40],
        "popular": with_popularity(products).order_by(*SORTS["popular"][1])[:10],
        "on_sale": products.on_sale()[:10],
        "best_sellers": products.filter(is_bestseller=True)[:8],
        "collections": Collection.objects.filter(is_featured=True)[:3],
        "gallery": GalleryImage.objects.filter(is_active=True)[:6],
    })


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
    if settings.PREVIEW_MODE:  # a temporary preview website must not appear in search results
        return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
    lines = ["User-agent: *", "Disallow: /admin/", "Disallow: /dashboard/", "Disallow: /account/", "Disallow: /order/",
             "Disallow: /cart/", "Disallow: /checkout/", f"Sitemap: {settings.SITE_URL}/sitemap.xml"]
    return HttpResponse("\n".join(lines), content_type="text/plain")


def page(request, slug):
    """An owner-edited page from the dashboard, or the built-in text until one is published."""
    custom = Page.objects.filter(slug=slug, is_published=True).first()
    if custom:
        return render(request, "core/page.html", {"page": custom})
    return render(request, f"core/{slug}.html")
