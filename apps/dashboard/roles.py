"""Staff roles. Each role is a Django group with a set of permissions; the owner can fine-tune them in
Dashboard > Staff > Roles. Roles are created once and never overwritten afterwards."""
from django.contrib.auth.models import Group, Permission
from django.db.models import Q

SUPER_ADMIN = "Super Admin"


def perms(*specs):
    """'orders.*' = every permission of the orders app, 'catalog.view_*' = all view permissions there."""
    return list(specs)


ROLES = {
    SUPER_ADMIN: perms("*"),
    "Administrator": perms("*"),
    "Store Manager": perms(
        "orders.*", "catalog.*", "stock.*", "couriers.*", "marketing.*", "core.*", "finance.view_*",
        "payments.view_*", "accounts.view_user", "accounts.change_user", "accounts.*customergroup",
        "accounts.*customernote", "accounts.change_customerprofile", "cart.view_cart",
        "dashboard.view_reports", "dashboard.view_finance", "dashboard.export_data", "dashboard.manage_settings",
        "dashboard.manage_couriers", "dashboard.view_auditlog", "marketplace.*"),
    "Order Manager": perms(
        "orders.view_order", "orders.change_order", "orders.view_refund", "orders.view_coupon",
        "couriers.*", "dashboard.manage_couriers", "catalog.view_product", "catalog.view_inventory",
        "accounts.view_user", "accounts.view_customernote", "accounts.add_customernote", "payments.view_payment",
        "stock.view_stockmovement", "stock.view_warehouse", "dashboard.export_data"),
    "Product Manager": perms(
        "catalog.*", "stock.view_*", "orders.view_order", "marketing.view_*", "core.*banner", "core.*galleryimage",
        "marketplace.view_*",
        "dashboard.view_reports", "dashboard.export_data"),
    "Inventory Manager": perms(
        "catalog.*", "stock.*", "orders.view_order", "dashboard.export_data"),
    "Accounts Manager": perms(
        "finance.*", "orders.view_order", "orders.*refund", "payments.view_payment", "couriers.view_*",
        "couriers.add_couriersettlement", "dashboard.manage_couriers", "dashboard.view_reports",
        "dashboard.view_finance", "dashboard.export_data", "catalog.view_product", "stock.view_*"),
    "Marketing Manager": perms(
        "marketing.*", "orders.*coupon", "core.*banner", "core.*galleryimage", "core.view_newslettersubscriber",
        "core.delete_newslettersubscriber", "core.*page", "catalog.view_*", "catalog.*collection", "catalog.*review",
        "catalog.change_category", "accounts.view_user", "accounts.view_customergroup", "cart.view_cart",
        "dashboard.view_reports"),
    "Customer Support": perms(
        "orders.view_order", "orders.change_order", "accounts.view_user", "accounts.view_customernote",
        "accounts.add_customernote", "core.view_contactmessage", "core.change_contactmessage",
        "catalog.view_product", "catalog.view_inventory", "catalog.view_review", "couriers.view_shipment"),
}

DESCRIPTIONS = {
    SUPER_ADMIN: "Everything, including staff accounts, backups and settings.",
    "Administrator": "Every area of the dashboard, except staff accounts, sign-in history and backups (Super Admin only).",
    "Product Manager": "Products, variants, prices, categories, collections, reviews and product photos on the homepage.",
    "Store Manager": "Runs the shop day to day: orders, products, stock, marketing, content and reports.",
    "Order Manager": "Confirms, packs and ships orders, books couriers and handles returns.",
    "Inventory Manager": "Products, stock, warehouses, suppliers and purchase orders.",
    "Accounts Manager": "Payments, refunds, expenses, courier settlements and profit reports.",
    "Marketing Manager": "Coupons, sales, campaigns, banners, pages and customer groups.",
    "Customer Support": "Looks up orders and customers, adds notes and answers messages.",
}


def matching(specs):
    if "*" in specs:
        return Permission.objects.all()
    query = Q(pk__in=[])
    for spec in specs:
        app, code = spec.split(".")
        if code == "*":
            query |= Q(content_type__app_label=app)
        elif code.startswith("*"):
            query |= Q(content_type__app_label=app, codename__endswith=code[1:])
        elif code.endswith("*"):
            query |= Q(content_type__app_label=app, codename__startswith=code[:-1])
        else:
            query |= Q(content_type__app_label=app, codename=code)
    return Permission.objects.filter(query)


def ensure_roles(**kwargs):
    """post_migrate: create missing roles with their starting permissions."""
    for name, specs in ROLES.items():
        group, created = Group.objects.get_or_create(name=name)
        if created:
            group.permissions.set(matching(specs))


def role_names():
    return list(ROLES)
