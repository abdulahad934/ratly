"""The Special Offer popup on the homepage.

Staff tick "Show in the homepage offer popup" on a sale (Dashboard > Sales, or Banners & Sliders > Special Offer Popup),
choose up to six of its products and put the sales and the products in order.
Each slide is one product that is really on offer right now: the sale is running, the product is published, has a
photo, has stock, and its discount price is the price shoppers pay. Nothing is shown when no product qualifies.
"""
from django.utils import timezone

from apps.catalog.models import Product

from .models import Promotion


def slides(limit=Promotion.POPUP_LIMIT):
    now = timezone.now()
    promos = (Promotion.objects.filter(in_popup=True, status=Promotion.Status.RUNNING, starts_at__lte=now,
                                       ends_at__gt=now)
              .order_by("popup_order", "ends_at", "pk").prefetch_related("popup_products"))
    found, seen = [], set()
    for promo in promos:
        on_offer = (Product.objects.visible().for_cards()
                    .filter(pk__in=promo.items.values("product"), discount_price__isnull=False))
        chosen = ordered(promo)
        if chosen:
            by_pk = {p.pk: p for p in on_offer.filter(pk__in=chosen)}
            candidates = [by_pk[pk] for pk in chosen if pk in by_pk]
        else:  # nothing chosen: the sale's newest product that qualifies
            candidates = on_offer.order_by("-is_featured", "-created_at", "-id")[:24]
        for product in candidates:
            if len(found) >= limit:
                return found
            if product.pk in seen or not qualifies(product):
                continue
            seen.add(product.pk)
            found.append({"product": product, "promotion": promo, "image": product.primary_image,
                          "price": product.discount_price, "was": product.price,
                          "save": product.price - product.discount_price,
                          "percent": product.discount_percent, "ends_at": promo.ends_at})
            if not chosen:
                break
    return found


def ordered(promo):
    """The chosen popup products of a sale in the staff's order (Banners & Sliders > Special Offer Popup); chosen
    products without a position follow in name order."""
    chosen = {p.pk: p for p in promo.popup_products.all()}
    sequence = [pk for pk in promo.popup_sequence or [] if pk in chosen]
    rest = sorted((pk for pk in chosen if pk not in sequence), key=lambda pk: (chosen[pk].name, pk))
    return sequence + rest


def qualifies(product):
    return (product.primary_image is not None and product.stock > 0
            and product.discount_price is not None and product.discount_price < product.price)
