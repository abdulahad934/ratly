"""The homepage sections the owner can switch on, off and reorder in Dashboard > Homepage."""

SECTIONS = [
    ("hero", "Hero slider", "Banners and sliders, placement Hero"),
    ("rail", "Product rail", "Campaigns in Content Management > Product Rails"),
    ("benefits", "Trust strip", "Delivery, payment, returns and support"),
    ("band", "Moving word band", "Collection names and slide labels in giant letters"),
    ("trending", "Trending categories", "Categories marked as trending"),
    ("new_arrivals", "New arrivals", "Products marked as new, with department tabs"),
    ("stories", "For her / For him", "Banners and sliders, placement Editorial (two)"),
    ("popular", "Popular products", "Best performing products"),
    ("sale", "The sale", "Products with a sale price"),
    ("best_sellers", "Best sellers", "Products marked as bestseller"),
    ("promo", "Promotion banner", "Banners and sliders, placement Promotion"),
    ("collections", "Shop the collections", "Collections shown on the homepage"),
    ("newsletter", "Newsletter sign-up", "Email sign-up form"),
    ("gallery", "Style gallery", "Gallery photos"),
]
KEYS = [key for key, _, _ in SECTIONS]
LABELS = {key: label for key, label, _ in SECTIONS}


def default():
    return [{"key": key, "on": True} for key in KEYS]


def clean(value):
    """Valid, complete list: unknown keys dropped, new sections added at the end (switched on)."""
    seen, result = set(), []
    for item in value if isinstance(value, list) else []:
        key = item.get("key") if isinstance(item, dict) else None
        if key in LABELS and key not in seen:
            seen.add(key)
            result.append({"key": key, "on": bool(item.get("on", True))})
    result += [{"key": key, "on": True} for key in KEYS if key not in seen]
    return result


def enabled(value):
    return [item["key"] for item in clean(value) if item["on"]]
