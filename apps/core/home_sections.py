"""The homepage sections the owner can switch on, off and reorder in Dashboard > Homepage.

The store homepage (banner slider, shortcut strip, category circles, deals and the product catalogue) comes first
and is on by default. The earlier sections (department rows, wholesale, the fashion-store sections) are still
available, switched off by default. A layout saved before the store homepage existed is treated as not saved
yet, so the store homepage shows until the owner saves a new layout.
"""

# (key, label, description, on by default)
SECTIONS = [
    ("shop_hero", "Promotional banner slider", "Banners & Sliders, placement Hero: desktop and mobile pictures, "
                                               "headline, button, order and schedule", True),
    ("shop_shortcuts", "Shortcut strip", "New arrivals, deals and departments that have products, plus the delivery, "
                                         "returns and payment promises from Settings", True),
    ("shop_categories", "Recommended categories", "One row of category circles (tick Trending on main categories "
                                                  "to choose them)", True),
    ("shop_deals", "Deals you can't miss", "Products with a real sale price; hidden while there are none", True),
    ("shop_catalogue", "Product catalogue", "Every published product not shown in Deals, with Load more", True),
    ("market_search", "Marketplace search", "Large product search", False),
    ("market_trust", "Why buy here", "Sold by the store, wholesale prices, payment and delivery", False),
    ("market_categories", "Categories for you", "Category sidebar, category circles and recently viewed", False),
    ("rail", "Product rail", "Campaigns in Content Management > Product Rails", False),
    ("market_trending", "Trending gadgets", "Most ordered and most saved gadgets", False),
    ("market_new", "New arrivals \u2013 Electronics", "Gadgets marked as new arrivals", False),
    ("market_mobile", "Popular mobile accessories", "Mobile Phones & Accessories", False),
    ("market_watches", "Smart watches & wearables", "Watches & Wearables (classic watches are left out)", False),
    ("market_computers", "Computers & gaming gadgets", "Computer Accessories and Gaming Accessories", False),
    ("market_smarthome", "Smart home devices", "Smart Home Devices, Security Cameras and LED & Lighting", False),
    ("market_audio", "Audio & Bluetooth products", "Wireless Earbuds & Headphones and Bluetooth Speakers", False),
    ("market_power", "Power banks & chargers", "Power Banks & Chargers", False),
    ("market_travel", "Travel & innovative gadgets", "Travel Gadgets and Innovative Consumer Products", False),
    ("market_grid", "Recommended gadgets", "Gadgets: featured first, then the newest, with Load more", False),
    ("market_signin", "Sign-in invitation", "Shown to visitors who are not signed in", False),
    ("market_featured", "Featured gadgets", "Gadgets marked as featured", False),
    ("market_wholesale", "Wholesale deals", "Gadgets with a minimum order or lower prices for larger orders", False),
    ("market_dropship", "Dropshipping products", "Gadgets we ship straight to your customer", False),
    ("market_electronics", "Electronics & gadgets", "Most popular gadgets in every gadget category", False),
    ("market_shoes", "Shoes & footwear", "A row of Shoes & Footwear", False),
    ("market_bags", "Bags & travel accessories", "A row of Bags & Travel Accessories", False),
    ("hero", "Full-screen hero (earlier design)", "Banners and sliders, placement Hero", False),
    ("benefits", "Trust strip", "Delivery, payment, returns and support", False),
    ("band", "Moving word band", "Collection names and slide labels in giant letters", False),
    ("trending", "Trending categories", "Categories marked as trending", False),
    ("new_arrivals", "New arrivals", "Products marked as new, with department tabs", False),
    ("stories", "For her / For him", "Banners and sliders, placement Editorial (two)", False),
    ("popular", "Popular products", "Best performing products", False),
    ("sale", "The sale", "Products with a sale price", False),
    ("best_sellers", "Best sellers", "Products marked as bestseller", False),
    ("promo", "Promotion banner", "Banners and sliders, placement Promotion", False),
    ("collections", "Shop the collections", "Collections shown on the homepage", False),
    ("newsletter", "Newsletter sign-up", "Email sign-up form", False),
    ("gallery", "Style gallery", "Gallery photos", False),
]
KEYS = [key for key, _, _, _ in SECTIONS]
LABELS = {key: label for key, label, _, _ in SECTIONS}
DEFAULT_ON = {key for key, _, _, on in SECTIONS if on}
MARKET_KEYS = {key for key in KEYS if key.startswith("market_")}
GADGET_KEYS = {"market_mobile", "market_computers", "market_smarthome", "market_audio", "market_power", "market_travel"}
STORE_KEYS = {"shop_hero", "shop_shortcuts", "shop_categories", "shop_deals", "shop_catalogue"}


def default():
    return [{"key": key, "on": key in DEFAULT_ON} for key in KEYS]


def clean(value):
    """Valid, complete list: unknown keys dropped, sections missing from it added at the end (switched off)."""
    items = value if isinstance(value, list) else []
    keys = {item.get("key") for item in items if isinstance(item, dict)}
    if not keys & STORE_KEYS:  # nothing saved yet, or saved before the store homepage
        return default()
    seen, result = set(), []
    for item in items:
        key = item.get("key") if isinstance(item, dict) else None
        if key in LABELS and key not in seen:
            seen.add(key)
            result.append({"key": key, "on": bool(item.get("on", True))})
    result += [{"key": key, "on": False} for key in KEYS if key not in seen]
    return result


def enabled(value):
    return [item["key"] for item in clean(value) if item["on"]]
