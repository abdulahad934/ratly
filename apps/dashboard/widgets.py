"""Overview widgets. Each staff member chooses which ones they see and in what order (DashboardLayout).
A widget appears only if the person also has the permission it needs."""
from .models import DashboardLayout

# key, label, width in columns of a 20-column grid, permission needed (None = any staff member)
WIDGETS = [
    ("kpis", "Key figures", 20, "dashboard.view_reports"),
    ("charts", "Sales & Revenue", 9, "dashboard.view_reports"),
    ("statuses", "Orders by Status", 6, "orders.view_order"),
    ("quick", "Quick Actions", 5, None),
    ("orders", "Recent Orders", 9, "orders.view_order"),
    ("top", "Top Selling Products", 6, "dashboard.view_reports"),
    ("low_stock", "Inventory Alert", 5, "catalog.view_inventory"),
    ("growth", "Customer Growth", 5, "dashboard.view_reports"),
    ("conversion", "Conversion Rate", 5, "dashboard.view_reports"),
    ("channels", "Revenue by Channel", 5, "dashboard.view_reports"),
    ("activity", "Live order activity", 10, "orders.view_order"),
    ("visits", "Website Traffic", 20, "dashboard.view_reports"),
]
HIDDEN_AT_FIRST = {"growth", "conversion", "channels", "activity"}  # available from Customise, off until someone turns it on
KEYS = [w[0] for w in WIDGETS]


def available(user):
    return [w for w in WIDGETS if w[3] is None or user.has_perm(w[3])]


def layout(user):
    """Returns (rows for the settings menu, {key: position} of the widgets to show)."""
    saved = DashboardLayout.objects.filter(user=user).first()
    order = [k for k in (saved.order if saved else []) if k in KEYS]
    order += [k for k in KEYS if k not in order]
    hidden = set(saved.hidden) if saved else set(HIDDEN_AT_FIRST)
    allowed = {w[0]: w for w in available(user)}
    rows = [{"key": k, "label": allowed[k][1], "on": k not in hidden} for k in order if k in allowed]
    shown = {row["key"]: n for n, row in enumerate(rows) if row["on"]}
    return rows, shown


def save(user, order, shown):
    order = [k for k in dict.fromkeys(order) if k in KEYS]
    hidden = [k for k in KEYS if k not in shown]
    DashboardLayout.objects.update_or_create(user=user, defaults={"order": order, "hidden": hidden})


def reset(user):
    DashboardLayout.objects.filter(user=user).delete()


SPAN = {w[0]: w[2] for w in WIDGETS}
