"""Shared pieces for dashboard views: page rendering, record tables and cells."""
from datetime import date, datetime
from decimal import Decimal

from django.shortcuts import render
from django.urls import reverse

from .filters import paginate
from django.core.cache import cache

from .nav import quick_actions, sidebar


def initials(user):
    name = user.get_full_name().split() or [user.email or "?"]
    return "".join(part[0] for part in name[:2]).upper()


def unread_messages(user):
    if not user.has_perm("core.view_contactmessage"):
        return 0
    count = cache.get("nav:unread-messages")
    if count is None:
        from apps.core.models import ContactMessage
        count = ContactMessage.objects.filter(is_handled=False).count()
        cache.set("nav:unread-messages", count, 30)
    return count


def page(request, template, active, title, context=None, crumbs=None):
    """Render a dashboard page with the sidebar, breadcrumbs and quick actions."""
    context = dict(context or {})
    user = request.user
    context.update(active=active, page_title=title, crumbs=crumbs or [], nav=sidebar(user, active),
                   quick=quick_actions(user), initials=initials(user), unread_messages=unread_messages(user))
    return render(request, template, context)


def link(text, url):
    return {"text": text, "href": url}


def badge(value, text):
    return {"badge": value, "text": text}


def money(value):
    return {"money": value}


def image(field):
    return {"image": field} if field else ""


def muted(text):
    return {"muted": text}


def records(request, *, active, title, queryset, columns, row, crumbs=None, filters=None, actions=None,
            intro="", empty="Nothing here yet.", export=None, sort=None, size=25, extra=None):
    """A searchable, sortable, paginated table.
    columns: [(heading, sort key or None, css)]; row(obj) -> list of cells (see link/badge/money)."""
    page_obj = paginate(queryset, request.GET, size)
    return page(request, "dashboard/records.html", active, title, {
        "rows": [list(zip(row(o), [c[2] for c in columns])) for o in page_obj], "columns": columns, "page": page_obj, "filters": filters or [],
        "actions": actions or [], "intro": intro, "empty": empty, "export": export, "sort": sort or "",
        **(extra or {})}, crumbs or [(title, None)])


def select(name, label, choices, value):
    return {"type": "select", "name": name, "label": label, "choices": choices, "value": value}


def search(value, placeholder="Search"):
    return {"type": "search", "name": "q", "label": "Search", "placeholder": placeholder, "value": value}


def dates(params):
    return [{"type": "date", "name": "start", "label": "From", "value": params.get("start", "")},
            {"type": "date", "name": "end", "label": "To", "value": params.get("end", "")}]


def action(label, url, icon="plus", style=""):
    return {"label": label, "url": url, "icon": icon, "style": style}


def crud_url(section, pk=None):
    return reverse("dashboard:crud_edit", args=[section, pk]) if pk else reverse("dashboard:crud", args=[section])


def is_cell_value(value):
    return isinstance(value, (str, int, Decimal, date, datetime, bool, dict)) or value is None
