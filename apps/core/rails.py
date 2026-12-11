"""Product rails: homepage campaigns shown as garments hanging on a clothing rail."""
from django.db.models import Prefetch

from apps.catalog.models import Product

from .models import ProductRail, RailItem


def pieces_query():
    """Rail items whose product the shop may show, with everything the rail draws."""
    return RailItem.objects.filter(product__in=Product.objects.visible()).select_related(
        "product__category").prefetch_related("product__images", "product__variants__inventory")


def build(rails):
    """[(rail, [items])] without rails that have nothing to hang."""
    result = []
    for rail in rails:
        items = list(rail.items.all())
        if items:
            result.append({"rail": rail, "items": items, "number": len(result) + 1})
    return result


def live():
    return build(ProductRail.objects.live().prefetch_related(Prefetch("items", queryset=pieces_query())))


def one(pk):
    return build(ProductRail.objects.filter(pk=pk).prefetch_related(Prefetch("items", queryset=pieces_query())))
