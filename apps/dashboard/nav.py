"""The sidebar: each link appears only for staff with its permission (the views check again on the server).

MENU is the sidebar: pages grouped by task, each group with a list that opens and closes. PAGES lists every dashboard
page for the search palette (Ctrl+K); the few not in the sidebar light up the item they belong to (its "also" keys)."""
from django.core.cache import cache
from django.urls import reverse

SUPER = "superuser"


def item(key, label, icon=None, name=None, args=(), perm=None, also=(), children=()):
    """A sidebar entry. name=None marks a feature that is not built yet ("Coming soon")."""
    return {"key": key, "label": label, "icon": icon, "name": name, "args": args, "perm": perm,
            "also": set(also), "children": list(children)}


MENU = [
    item("overview", "Dashboard", "layout-dashboard", "dashboard:overview", also={"notifications", "security", "downloads"}),
    item("sales", "Orders", "shopping-cart", children=[
        item("orders", "All orders", None, "dashboard:orders", perm="orders.view_order"),
        item("transactions", "Online payments", None, "dashboard:transactions", perm="payments.view_payment"),
        item("settlements", "Courier payments", None, "dashboard:settlements", perm="couriers.view_couriersettlement"),
        item("abandoned", "Abandoned carts", None, "dashboard:abandoned", perm="cart.view_cart"),
    ]),
    item("catalogue", "Products", "package", children=[
        item("products", "All products", None, "dashboard:products", perm="catalog.view_product"),
        item("product_new", "Add product", None, "dashboard:product_new", perm="catalog.add_product"),
        item("needs_review", "Needs review", None, "dashboard:needs_review", perm="catalog.view_product"),
        item("categories", "Categories", None, "dashboard:crud", ("categories",), "catalog.view_category"),
        item("collections", "Collections", None, "dashboard:crud", ("collections",), "catalog.view_collection"),
        item("brands", "Brands", None, "dashboard:crud", ("brands",), "catalog.view_size"),
        item("sizes", "Sizes & colours", None, "dashboard:crud", ("sizes",), "catalog.view_size", also={"colours"}),
        item("size-guides", "Size guides", None, "dashboard:crud", ("size-guides",), "catalog.view_size"),
    ]),
    item("stock", "Inventory", "boxes", children=[
        item("inventory", "Stock levels", None, "dashboard:inventory", perm="catalog.view_inventory"),
        item("movements", "Stock history", None, "dashboard:movements", perm="stock.view_stockmovement"),
        item("purchases", "Purchase orders", None, "dashboard:purchases", perm="stock.view_purchaseorder"),
        item("suppliers", "Suppliers", None, "dashboard:crud", ("suppliers",), "stock.view_supplier"),
        item("warehouses", "Warehouses", None, "dashboard:crud", ("warehouses",), "stock.view_warehouse"),
        item("damages", "Damaged goods", None, "dashboard:damages", perm="stock.view_damagerecord"),
    ]),
    item("people", "Customers", "users", children=[
        item("customers", "All customers", None, "dashboard:customers", perm="accounts.view_user"),
        item("groups", "Customer groups", None, "dashboard:crud", ("customer-groups",), "accounts.view_customergroup"),
        item("quotations", "Quotation requests", None, "dashboard:quotations", perm="marketplace.answer_buyers"),
        item("samples", "Sample requests", None, "dashboard:samples", perm="marketplace.answer_buyers"),
        item("reviews", "Reviews & ratings", None, "dashboard:crud", ("reviews",), "catalog.view_review"),
        item("contact", "Contact messages", None, "dashboard:crud", ("messages",), "core.view_contactmessage"),
    ]),
    item("messages", "Messages", "message-square", "dashboard:messages", perm="marketplace.view_conversation"),
    item("delivery", "Shipping", "truck", children=[
        item("shipments", "Shipments", None, "dashboard:shipments", perm="couriers.view_shipment"),
        item("couriers", "Couriers", None, "dashboard:couriers", perm="dashboard.manage_couriers"),
    ]),
    item("refunds", "Returns", "rotate-ccw", "dashboard:refunds", perm="orders.view_refund"),
    item("marketing", "Marketing", "megaphone", children=[
        item("campaigns", "Campaigns", None, "dashboard:campaigns", perm="marketing.view_campaign"),
        item("coupons", "Coupons & vouchers", None, "dashboard:crud", ("coupons",), "orders.view_coupon"),
        item("promotions", "Promotions", None, "dashboard:promotions", perm="marketing.view_promotion"),
        item("email_sms", "Email & SMS", None, "dashboard:email_sms", perm="core.view_newslettersubscriber",
             also={"subscribers"}),
        item("loyalty", "Loyalty"),
    ]),
    item("content", "Content Management", "layout-template", children=[
        item("homepage", "Homepage", None, "dashboard:homepage", perm="core.change_banner"),
        item("banners", "Banners & Sliders", None, "dashboard:sliders", perm="core.view_banner"),
        item("rails", "Product rails", None, "dashboard:rails", perm="core.view_banner"),
        item("pages", "Pages", None, "dashboard:crud", ("pages",), "core.view_page"),
        item("gallery", "Gallery", None, "dashboard:crud", ("gallery",), "core.view_galleryimage"),
        item("seo", "SEO", None, "dashboard:seo", perm="catalog.view_product"),
        item("blog", "Blog"),
        item("menus", "Menus"),
    ]),
    item("numbers", "Reports", "chart-column", children=[
        item("reports", "Sales & reports", None, "dashboard:reports", perm="dashboard.view_reports", also={"revenue"}),
        item("expenses", "Expenses", None, "dashboard:crud", ("expenses",), "finance.view_expense"),
    ]),
    item("setup", "Settings", "settings", children=[
        item("settings", "Store settings", None, "dashboard:settings", perm="dashboard.manage_settings"),
        item("payments", "Payment methods", None, "dashboard:payments", perm="payments.view_payment",
             also={"bkash", "nagad", "cod"}),
        item("staff", "Staff", None, "dashboard:staff", perm=SUPER),
        item("roles", "Roles & permissions", None, "dashboard:roles", perm=SUPER),
        item("audit", "Activity log", None, "dashboard:audit", perm="dashboard.view_auditlog"),
        item("logins", "Sign-ins", None, "dashboard:logins", perm=SUPER),
        item("health", "System health", None, "dashboard:health", perm=SUPER),
        item("backups", "Backups & jobs", None, "dashboard:backups", perm=SUPER),
    ]),
]

# Every page, for the search palette: (group, [(key, label, icon, url name, args, permission)])
PAGES = [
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
        ("needs_review", "Products that need review", "triangle-alert", "dashboard:needs_review", (),
         "catalog.view_product"),
        ("brands", "Brands", "tag", "dashboard:crud", ("brands",), "catalog.view_size"),
        ("size-guides", "Size guides", "ruler", "dashboard:crud", ("size-guides",), "catalog.view_size"),
        ("sizes", "Sizes", "ruler", "dashboard:crud", ("sizes",), "catalog.view_size"),
        ("colours", "Colours", "palette", "dashboard:crud", ("colours",), "catalog.view_color"),
        ("reviews", "Reviews and ratings", "star", "dashboard:crud", ("reviews",), "catalog.view_review"),
    ]),
    ("Customer requests", [
        ("messages", "Messages and product inquiries", "message-circle", "dashboard:messages", (),
         "marketplace.view_conversation"),
        ("message_analytics", "Inquiry analytics", "chart-column", "dashboard:message_analytics", (),
         "marketplace.view_conversation"),
        ("quotations", "Quotation requests (RFQ)", "file-text", "dashboard:quotations", (),
         "marketplace.answer_buyers"),
        ("samples", "Sample requests", "package", "dashboard:samples", (),
         "marketplace.answer_buyers"),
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
        ("email_sms", "Email and SMS", "mail", "dashboard:email_sms", (), "core.view_newslettersubscriber"),
        ("subscribers", "Subscribers", "mail", "dashboard:crud", ("subscribers",), "core.view_newslettersubscriber"),
    ]),
    ("Website", [
        ("homepage", "Homepage", "house", "dashboard:homepage", (), "core.change_banner"),
        ("rails", "Product rails (clothes rail campaigns)", "layers", "dashboard:rails", (), "core.view_banner"),
        ("banners", "Banners and sliders (every storefront carousel)", "image", "dashboard:sliders", (), "core.view_banner"),
        ("hero_slides", "Homepage hero slides", "image", "dashboard:crud", ("banners",), "core.view_banner"),
        ("gallery", "Gallery", "image", "dashboard:crud", ("gallery",), "core.view_galleryimage"),
        ("pages", "Pages and policies", "file-text", "dashboard:crud", ("pages",), "core.view_page"),
        ("seo", "SEO", "globe", "dashboard:seo", (), "catalog.view_product"),
        ("contact", "Contact form messages", "mail", "dashboard:crud", ("messages",), "core.view_contactmessage"),
        ("settings", "Store settings", "settings", "dashboard:settings", (), "dashboard.manage_settings"),
    ]),
    ("Setup", [
        ("payments", "Payment methods", "wallet", "dashboard:payments", (), "payments.view_payment"),
        ("couriers", "Couriers", "truck", "dashboard:couriers", (), "dashboard.manage_couriers"),
        ("staff", "Staff and roles", "user-cog", "dashboard:staff", (), SUPER),
        ("roles", "Roles and permissions", "shield", "dashboard:roles", (), SUPER),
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


def _entry(entry, user, active):
    built = {"key": entry["key"], "label": entry["label"], "icon": entry["icon"], "soon": not entry["name"],
             "url": url(entry["name"], entry["args"]) if entry["name"] else "",
             "active": bool(entry["name"]) and (active == entry["key"] or active in entry["also"])}
    if entry["key"] == "orders":
        built["badge"] = pending_orders()
    elif entry["key"] == "messages":
        from .views.messages import waiting_count
        built["badge"] = waiting_count(user)
    return built


def sidebar(user, active):
    """The menu for this user. A group shows when the user may open at least one page in it."""
    menu = []
    for entry in MENU:
        if entry["children"]:
            children = [_entry(c, user, active) for c in entry["children"] if c["name"] is None or allowed(user, c["perm"])]
            if not any(c["url"] for c in children):
                continue
            first = next(c["url"] for c in children if c["url"])
            menu.append({"key": entry["key"], "label": entry["label"], "icon": entry["icon"], "children": children,
                         "url": first, "active": any(c["active"] for c in children),
                         "badge": next((c["badge"] for c in children if c.get("badge")), 0),
                         "warm": entry["key"] == "sales"})
        elif allowed(user, entry["perm"]):
            menu.append(_entry(entry, user, active))
    return menu


def pending_orders():
    """New orders waiting to be confirmed (the number on the Orders menu item)."""
    count = cache.get("nav:pending-orders")
    if count is None:
        from apps.orders.models import Order
        count = Order.objects.filter(status=Order.Status.PENDING).count()
        cache.set("nav:pending-orders", count, 30)
    return count


def pages(user, term=""):
    """Dashboard pages this user may open whose name matches term (for the search palette)."""
    term = term.lower()
    found, seen = [], set()
    for group, links in PAGES:
        for key, label, icon, name, args, perm in links:
            if allowed(user, perm) and key not in seen and (term in label.lower() or term in group.lower()):
                seen.add(key)
                found.append({"label": label, "group": group or "General", "icon": icon, "url": url(name, args)})
    return found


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
