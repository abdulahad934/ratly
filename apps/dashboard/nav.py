"""The sidebar: each link appears only for staff with its permission (the views check again on the server)."""
from django.urls import reverse

SUPER = "superuser"

# (group, [(key, label, icon, url name, args, permission)])
NAV = [
    ("", [
        ("overview", "Dashboard", "layout-dashboard", "dashboard:overview", (), None),
        ("notifications", "Notifications", "bell", "dashboard:notifications_page", (), None),
        ("reports", "Reports and analytics", "chart-column", "dashboard:reports", (), "dashboard.view_reports"),
    ]),
    ("Sales", [
        ("orders", "Orders", "package", "dashboard:orders", (), "orders.view_order"),
        ("shipments", "Courier and shipping", "truck", "dashboard:shipments", (), "couriers.view_shipment"),
        ("refunds", "Returns and refunds", "undo-2", "dashboard:refunds", (), "orders.view_refund"),
        ("customers", "Customers and CRM", "users", "dashboard:customers", (), "accounts.view_user"),
        ("abandoned", "Abandoned carts", "shopping-cart", "dashboard:abandoned", (), "cart.view_cart"),
    ]),
    ("Catalogue", [
        ("products", "Products", "tag", "dashboard:products", (), "catalog.view_product"),
        ("categories", "Categories", "layers", "dashboard:crud", ("categories",), "catalog.view_category"),
        ("collections", "Collections", "layout-template", "dashboard:crud", ("collections",), "catalog.view_collection"),
        ("sizes", "Sizes", "ruler", "dashboard:crud", ("sizes",), "catalog.view_size"),
        ("colours", "Colours", "palette", "dashboard:crud", ("colours",), "catalog.view_color"),
        ("reviews", "Reviews and ratings", "star", "dashboard:crud", ("reviews",), "catalog.view_review"),
    ]),
    ("Inventory", [
        ("inventory", "Stock levels", "boxes", "dashboard:inventory", (), "catalog.view_inventory"),
        ("movements", "Stock history", "history", "dashboard:movements", (), "stock.view_stockmovement"),
        ("purchases", "Purchase orders", "clipboard-list", "dashboard:purchases", (), "stock.view_purchaseorder"),
        ("suppliers", "Suppliers", "building-2", "dashboard:crud", ("suppliers",), "stock.view_supplier"),
        ("warehouses", "Warehouses", "warehouse", "dashboard:crud", ("warehouses",), "stock.view_warehouse"),
        ("damages", "Damaged goods", "triangle-alert", "dashboard:damages", (), "stock.view_damagerecord"),
    ]),
    ("Payments and finance", [
        ("revenue", "Sales and revenue", "trending-up", "dashboard:reports?report=sales", (), "dashboard.view_reports"),
        ("transactions", "Payments", "credit-card", "dashboard:transactions", (), "payments.view_payment"),
        ("bkash", "bKash", "smartphone", "dashboard:payment_method", ("bkash",), "payments.view_payment"),
        ("nagad", "Nagad", "smartphone", "dashboard:payment_method", ("nagad",), "payments.view_payment"),
        ("cod", "Cash on Delivery", "banknote", "dashboard:payment_method", ("cod",), "payments.view_payment"),
        ("settlements", "Courier payments", "hand-coins", "dashboard:settlements", (), "couriers.view_couriersettlement"),
        ("expenses", "Expenses", "receipt", "dashboard:crud", ("expenses",), "finance.view_expense"),
    ]),
    ("Marketing", [
        ("coupons", "Discounts and coupons", "tags", "dashboard:crud", ("coupons",), "orders.view_coupon"),
        ("promotions", "Sales and flash sales", "zap", "dashboard:promotions", (), "marketing.view_promotion"),
        ("campaigns", "Email campaigns", "send", "dashboard:campaigns", (), "marketing.view_campaign"),
        ("groups", "Customer groups", "users", "dashboard:crud", ("customer-groups",), "accounts.view_customergroup"),
        ("subscribers", "Subscribers", "mail", "dashboard:crud", ("subscribers",), "core.view_newslettersubscriber"),
    ]),
    ("Website", [
        ("homepage", "Homepage", "house", "dashboard:homepage", (), "core.change_banner"),
        ("banners", "Banners and sliders", "image", "dashboard:crud", ("banners",), "core.view_banner"),
        ("gallery", "Gallery", "image", "dashboard:crud", ("gallery",), "core.view_galleryimage"),
        ("pages", "Pages and policies", "file-text", "dashboard:crud", ("pages",), "core.view_page"),
        ("seo", "SEO", "globe", "dashboard:seo", (), "catalog.view_product"),
        ("messages", "Messages", "message-square", "dashboard:crud", ("messages",), "core.view_contactmessage"),
        ("settings", "Store settings", "settings", "dashboard:settings", (), "dashboard.manage_settings"),
    ]),
    ("Setup", [
        ("payments", "Payment methods", "wallet", "dashboard:payments", (), "payments.view_payment"),
        ("couriers", "Couriers", "truck", "dashboard:couriers", (), "dashboard.manage_couriers"),
        ("staff", "Staff and roles", "user-cog", "dashboard:staff", (), SUPER),
        ("audit", "Activity log", "shield-check", "dashboard:audit", (), "dashboard.view_auditlog"),
        ("logins", "Sign-in activity", "key-round", "dashboard:logins", (), SUPER),
        ("health", "Security and health", "circle-check", "dashboard:health", (), SUPER),
        ("backups", "Backups and jobs", "database", "dashboard:backups", (), SUPER),
    ]),
]


def allowed(user, perm):
    if perm is None:
        return True
    if perm == SUPER:
        return user.is_superuser
    return user.has_perm(perm)


def url(name, args):
    """A URL name may carry a fixed query string: "dashboard:reports?report=sales"."""
    name, _, query = name.partition("?")
    return reverse(name, args=args) + (f"?{query}" if query else "")


def sidebar(user, active):
    groups = []
    for title, links in NAV:
        items = [{"key": key, "label": label, "icon": icon, "url": url(name, args), "active": key == active}
                 for key, label, icon, name, args, perm in links if allowed(user, perm)]
        if items:
            groups.append({"title": title, "items": items})
    return groups


QUICK = [
    ("New product", "dashboard:product_new", "catalog.add_product", "n p"),
    ("Stock adjustment", "dashboard:stock_adjust", "stock.add_stockmovement", "n s"),
    ("Purchase order", "dashboard:purchase_new", "stock.add_purchaseorder", ""),
    ("Coupon", "dashboard:crud_new", "orders.add_coupon", ""),
    ("Expense", "dashboard:crud_new", "finance.add_expense", "n e"),
    ("Sale or flash sale", "dashboard:promotion_new", "marketing.add_promotion", ""),
]
QUICK_ARGS = {"Coupon": ("coupons",), "Expense": ("expenses",)}


def quick_actions(user):
    return [{"label": label, "url": reverse(name, args=QUICK_ARGS.get(label, ())), "key": key}
            for label, name, perm, key in QUICK if user.has_perm(perm)]
