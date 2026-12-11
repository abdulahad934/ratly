"""Overview widgets. Each staff member chooses which ones they see and in what order (DashboardLayout).
A widget appears only if the person also has the permission it needs."""
from .models import DashboardLayout

# key, label, width ("full" or "half"), permission needed (None = any staff member)
WIDGETS = [
    ("kpis", "Key figures", "full", "dashboard.view_reports"),
    ("statuses", "Orders by status", "full", "orders.view_order"),
    ("charts", "Sales and customer charts", "full", "dashboard.view_reports"),
    ("activity", "Live order activity", "half", "orders.view_order"),
    ("orders", "Recent orders", "half", "orders.view_order"),
    ("top", "Best sellers", "half", "dashboard.view_reports"),
    ("methods", "Payment methods", "half", "dashboard.view_reports"),
    ("low_stock", "Low stock", "half", "catalog.view_inventory"),
]
KEYS = [w[0] for w in WIDGETS]


def available(user):
    return [w for w in WIDGETS if w[3] is None or user.has_perm(w[3])]


def layout(user):
    """Returns (rows for the settings menu, {key: position} of the widgets to show)."""
    saved = DashboardLayout.objects.filter(user=user).first()
    order = [k for k in (saved.order if saved else []) if k in KEYS]
    order += [k for k in KEYS if k not in order]
    hidden = set(saved.hidden if saved else [])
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
