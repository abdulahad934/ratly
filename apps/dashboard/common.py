"""Shared pieces for dashboard views: page rendering, record tables and cells."""
from datetime import date, datetime
from decimal import Decimal

from django.shortcuts import render
from django.urls import reverse

from .filters import get, paginate
from .nav import quick_actions, sidebar


def initials(user):
    name = user.get_full_name().split() or [user.label]
    return "".join(part[0] for part in name[:2]).upper()


def page(request, template, active, title, context=None, crumbs=None):
    """Render a dashboard page with the sidebar, breadcrumbs and quick actions."""
    context = dict(context or {})
    user = request.user
    menu = sidebar(user, active)
    context.update(active=active, page_title=title, crumbs=crumbs or [], nav=menu, quick=quick_actions(user),
                   initials=initials(user), waiting_messages=next((i["badge"] for i in menu if i["key"] == "messages"), 0))
    return render(request, template, context)


def link(text, url, panel=False, sub="", image=None):
    """panel=True: the record also opens beside the list. sub: a second, quieter line. image: a photo in front
    (None = no photo column, "" = the empty picture)."""
    return {"text": text, "href": url, "panel": panel, "sub": sub, "photo": image}


def tab(label, url, active=False, count=None):
    return {"label": label, "url": url, "active": active, "count": count}


def tabs_for(params, key, options, default=""):
    """Tabs over one table. options: [(value, label, count)]. Keeps the search term when the tab changes."""
    current = params.get(key, default)
    out = []
    for value, label, count in options:
        query = params.copy()
        query.pop("page", None)
        query.pop(key, None)
        if value != default:
            query[key] = value
        out.append(tab(label, "?" + query.urlencode(), value == current, count))
    return out


def switch(url, on, label):
    """A toggle that saves straight away (label says what it switches, for screen readers)."""
    return {"switch": url, "on": on, "label": label}


def badge(value, text):
    return {"badge": value, "text": text}


def money(value):
    return {"money": value}


def image(field):
    return {"image": field} if field else ""


def muted(text):
    return {"muted": text}


def records(request, *, active, title, queryset, columns, row, crumbs=None, filters=None, actions=None,
            intro="", empty="Nothing here yet.", export=None, sort=None, size=25, extra=None, tabs=None, dock=False,
            attrs=None):
    """A searchable, sortable, paginated table. dock=True keeps the chosen record open next to the list.
    columns: [(heading, sort key or None, css)]; row(obj) -> list of cells (see link/badge/money)."""
    page_obj = paginate(queryset, request.GET, size)
    clear = any(get(request.GET, f["name"]) for f in filters or [] if f["type"] != "hidden")
    return page(request, "dashboard/records.html", active, title, {
        "rows": [{"cells": list(zip(row(o), [c[2] for c in columns])), "attrs": attrs(o) if attrs else {}}
                 for o in page_obj], "clear": clear, "columns": columns, "page": page_obj, "filters": filters or [],
        "actions": actions or [], "intro": intro, "empty": empty, "export": export, "sort": sort or "",
        "tabs": tabs or [], "dock": dock,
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
