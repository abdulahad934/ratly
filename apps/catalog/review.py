"""What a shoe still needs before its page can be trusted: shown to staff in Dashboard > Products > Needs review."""
from .models import Product

KINDS = [  # (key, label for the filter)
    ("demo", "Demo data"), ("photos", "Photos"), ("sizes", "Sizes"), ("guide", "Size guide"), ("stock", "Stock"),
    ("facts", "Brand and materials"), ("cost", "Cost price"),
]
ENOUGH_PHOTOS = 4


def is_demo(product):
    return product.sku.startswith("DEMO-") or product.details.startswith("Demo product")


def issues(product, costs=False):
    """[(kind, text)]. costs: only for staff with finance access."""
    found = []
    variants = list(product.variants.all())
    if is_demo(product):
        found.append(("demo", "Demo entry: price, offer, stock, sizes and text are not confirmed"))
    photos = len(product.gallery)
    if photos < ENOUGH_PHOTOS:
        found.append(("photos", "No photos" if not photos else
                      f"Only {photos} photo{'' if photos == 1 else 's'} (aim for {ENOUGH_PHOTOS} or more)"))
    unsized = [v for v in variants if not v.size_id]
    if len(unsized) == len(variants):
        found.append(("sizes", "No sizes, so it cannot be sold"))
    elif unsized:
        found.append(("sizes", f"{len(unsized)} option(s) without a size cannot be sold"))
    chart = product.chart()
    if chart is None:
        found.append(("guide", "No size guide from the supplier"))
    else:
        missing = [s.name for s in product.sizes if s.name not in chart.eu_sizes]
        if missing:
            found.append(("guide", f"Size guide has no row for EU {', '.join(missing)}"))
        gaps = [name for name, there in (("UK sizes", chart.has_uk), ("foot length", chart.has_cm)) if not there]
        if gaps:
            found.append(("guide", f"Size guide has no {' or '.join(gaps)}"))
    sold_out = [v.label for v in variants if v.size_id and v.stock < 1]
    if sold_out:
        shown = ", ".join(sold_out[:6]) + (f" and {len(sold_out) - 6} more" if len(sold_out) > 6 else "")
        found.append(("stock", f"Out of stock: {shown}"))
    facts = [name for name, value in (("brand", product.brand_id), ("upper material", product.upper_material),
                                      ("sole", product.sole_material), ("closure", product.closure),
                                      ("country", product.made_in)) if not value]
    if facts:
        found.append(("facts", f"Missing: {', '.join(facts)}"))
    if costs and product.cost_price is None:
        found.append(("cost", "No cost price"))
    return found


def to_review():
    """Every shoe that is on sale or being prepared."""
    return Product.objects.footwear().exclude(status=Product.Status.ARCHIVED).select_related(
        "brand", "size_chart", "category__parent").prefetch_related(
        "images", "variants__size", "variants__color", "variants__inventory").order_by("status", "name")
