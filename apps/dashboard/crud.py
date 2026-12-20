"""List / add / edit / delete screens for the simpler tables."""
from django import forms
from django.contrib import messages
from django.db.models import F, ProtectedError, Q
from django.db.models.functions import Coalesce
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from apps.accounts.models import CustomerGroup
from apps.catalog.models import Brand, Category, Collection, Color, Review, Size, SizeChart
from apps.core.models import Banner, ContactMessage, GalleryImage, NewsletterSubscriber, Page
from apps.finance.models import Expense
from apps.orders.models import Coupon
from apps.stock.models import Supplier, Warehouse

from .access import check_staff
from .audit import audit, diff, snapshot
from .common import badge, image, link, money, muted, page, records
from .filters import date_range, get
from .forms import SizeChartForm


def date_time():
    return forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


# columns: (heading, attribute). search: fields for the search box. nav: sidebar key.
SECTIONS = {
    "categories": {"model": Category, "columns": [("Photo", "image"), ("Name", "__str__"), ("Menu heading", "group"),
                                                 ("Trending", "is_trending"), ("Visible", "is_active")],
                   "fields": ["name", "parent", "menu_label", "group", "style", "description", "image", "menu_image",
                              "is_trending", "is_active", "needs_size", "order", "slug"],
                   "order_by": [Coalesce("parent__order", "order"), F("parent").asc(nulls_first=True), "order", "name"],
                   "search": ["name", "parent__name"], "related": ["parent"],
                   "intro": "The shop shows a category once it has a published product, so the full list can be prepared "
                            "here. Shop by Category on the homepage shows subcategories with a photo, in Order; to "
                            "choose them yourself, tick Trending (at most 24). A category without its own Photo uses "
                            "a photo of one of its products. Style family feeds the Style filter and the homepage "
                            "rows such as Sandals."},
    "brands": {"model": Brand, "columns": [("Name", "name"), ("Order", "order")],
               "fields": ["name", "description", "order", "slug"], "search": ["name"], "permission": "size"},
    "size-guides": {"model": SizeChart, "form": SizeChartForm, "permission": "size",
                    "columns": [("Name", "name"), ("Brand", "brand"), ("Department", "department"),
                                ("UK sizes", "has_uk"), ("Foot length", "has_cm"), ("General", "is_general"),
                                ("Visible", "is_active")],
                    "related": ["brand", "department"], "search": ["name", "brand__name"],
                    "intro": "EU and UK sizes with the foot length in centimetres. Use the conversions supplied for the "
                             "brand or model. A product uses the guide chosen on its own page, or else its brand's. "
                             "Products without one are listed under Products > Needs review."},
    "sizes": {"model": Size, "columns": [("Name", "name"), ("Order", "order")], "fields": ["name", "order"],
              "search": ["name"]},
    "colours": {"model": Color, "columns": [("Colour", "hex_code"), ("Name", "name")], "fields": ["name", "hex_code"],
                "widgets": {"hex_code": forms.TextInput(attrs={"type": "color"})}, "search": ["name"]},
    "coupons": {"model": Coupon, "columns": [("Code", "code"), ("Type", "get_kind_display"), ("Value", "value"),
                                             ("Used", "used_count"), ("Ends", "ends_at"), ("Active", "is_active")],
                "fields": ["code", "kind", "value", "min_order", "max_discount", "starts_at", "ends_at", "usage_limit",
                           "once_per_customer", "is_active"],
                "widgets": {"starts_at": date_time(), "ends_at": date_time()}, "search": ["code"],
                "intro": "Coupon results (orders and sales) are in Reports > Campaigns."},
    "banners": {"model": Banner, "columns": [("Photo", "image"), ("Title", "title"), ("Place", "get_placement_display"),
                                             ("Visible", "is_active"), ("Order", "order"), ("From", "starts_at"),
                                             ("Until", "ends_at")],
                "fields": ["placement", "title", "subtitle", "button_text", "link", "image", "product_image", "mobile_image",
                           "text_tone", "tab_label", "eyebrow", "order", "starts_at", "ends_at", "is_active"],
                "widgets": {"starts_at": date_time(), "ends_at": date_time()},
                "search": ["title"], "intro": "Hero slides are the big promotional slider at the top of the homepage: "
                                             "a background, a cut-out product picture that slides in, a headline, a "
                                             "description, and a button that leads to a category or collection, such as "
                                             "/shop/men/ or /shop/footwear/?style=sandals. "
                                             "Order sets the order; Show from and Show until schedule "
                                             "a campaign. The slider moves on by itself unless you switch that off in "
                                             "Settings > Homepage."},
    "collections": {"model": Collection, "columns": [("Photo", "image"), ("Name", "name"), ("On homepage", "is_featured")],
                    "fields": ["name", "description", "image", "categories", "products", "is_featured", "order", "slug"],
                    "widgets": {"products": forms.CheckboxSelectMultiple, "categories": forms.CheckboxSelectMultiple},
                    "search": ["name"],
                    "intro": "A collection holds every product of the categories you tick, plus the products you tick one "
                             "by one. It appears in the shop menu as soon as it has a published product."},
    "gallery": {"model": GalleryImage, "columns": [("Photo", "image"), ("Description", "alt_text"), ("Visible", "is_active")],
                "fields": "__all__"},
    "reviews": {"model": Review, "columns": [("Product", "product"), ("Customer", "user"), ("Rating", "rating"),
                                             ("Review", "body"), ("Approved", "is_approved")],
                "fields": ["is_approved"], "show": ["product", "user", "rating", "title", "body"], "no_add": True,
                "search": ["body", "product__name"], "related": ["product", "user"]},
    "messages": {"model": ContactMessage, "columns": [("From", "name"), ("Subject", "subject"), ("Date", "created_at"),
                                                      ("Handled", "is_handled")],
                 "fields": ["is_handled"], "show": ["name", "email", "phone", "subject", "message"], "no_add": True,
                 "search": ["name", "email", "subject"]},
    "subscribers": {"model": NewsletterSubscriber, "columns": [("Email", "email"), ("Joined", "created_at")],
                    "fields": ["email"], "no_add": True, "search": ["email"]},
    "warehouses": {"model": Warehouse, "columns": [("Name", "name"), ("Code", "code"), ("Main", "is_default"),
                                                   ("In use", "is_active"), ("Order", "priority")],
                   "fields": ["name", "code", "address", "is_default", "is_active", "priority"],
                   "intro": "Online orders take stock from the main warehouse first, then the others in order.",
                   "protect_last": True},
    "suppliers": {"model": Supplier, "columns": [("Name", "name"), ("Contact", "contact_person"), ("Phone", "phone"),
                                                 ("Active", "is_active")],
                  "fields": ["name", "contact_person", "phone", "email", "address", "notes", "is_active"],
                  "search": ["name", "contact_person", "phone"]},
    "expenses": {"model": Expense, "columns": [("Date", "spent_on"), ("Category", "get_category_display"),
                                               ("Description", "description"), ("Paid with", "get_paid_with_display"),
                                               ("Amount", "amount")],
                 "fields": ["spent_on", "category", "description", "amount", "paid_with", "reference", "receipt"],
                 "widgets": {"spent_on": forms.DateInput(attrs={"type": "date"})}, "search": ["description", "reference"],
                 "dates": "spent_on", "money": ["amount"], "stamp_user": True,
                 "intro": "Running costs for the profit and loss report. Courier charges per parcel are counted "
                          "automatically from Shipments, so do not add them here."},
    "pages": {"model": Page, "columns": [("Page", "get_slug_display"), ("Title", "title"), ("Published", "is_published"),
                                         ("Updated", "updated_at")],
              "fields": ["slug", "title", "body", "is_published"],
              "widgets": {"body": forms.Textarea(attrs={"rows": 22})},
              "intro": "Write your own About, Privacy, Returns, Delivery and Terms pages. Until a page is published "
                       "here, the shop shows its built-in text. Leave a blank line between paragraphs; start a line "
                       "with ## for a heading and - for a list."},
    "customer-groups": {"model": CustomerGroup, "columns": [("Name", "name"), ("Description", "description")],
                        "fields": ["name", "description"], "search": ["name"],
                        "intro": "Groups such as VIP or Wholesale. Add customers to them from each customer's page. "
                                 "A group named VIP counts towards the VIP segment."},
}
NAV_KEYS = {"customer-groups": "groups"}


def permission(section, action):
    """Brands and size guides belong to whoever manages the sizes, so roles made earlier need no change."""
    meta = section["model"]._meta
    return f"{meta.app_label}.{action}_{section.get('permission', meta.model_name)}"


def get_section(request, name, action):
    section = SECTIONS.get(name)
    if section is None or (action == "add" and section.get("no_add")):
        raise Http404
    meta = section["model"]._meta
    denied = check_staff(request, permission(section, action))
    info = {"section": name, "title": meta.verbose_name_plural.capitalize(), "singular": meta.verbose_name,
            "no_add": section.get("no_add")}
    return section, info, denied


def cell(obj, attribute, conf):
    value = getattr(obj, attribute)
    value = value() if callable(value) else value
    if attribute in ("image",):
        return image(value)
    if attribute == "hex_code":
        return {"swatch": value}
    if attribute in conf.get("money", []):
        return money(value)
    if isinstance(value, bool):
        return badge("yes" if value else "no", "Yes" if value else "No")
    return value if value not in (None, "") else muted("-")


def index(request, section):
    conf, info, denied = get_section(request, section, "view")
    if denied:
        return denied
    model = conf["model"]
    found = model.objects.select_related(*conf.get("related", [])).order_by(*conf.get("order_by", model._meta.ordering))
    term = get(request.GET, "q")
    if term and conf.get("search"):
        query = Q()
        for field in conf["search"]:
            query |= Q(**{f"{field}__icontains": term})
        found = found.filter(query)
    if conf.get("dates"):
        found = date_range(found, request.GET, conf["dates"])
    can_add = not conf.get("no_add") and request.user.has_perm(permission(conf, "add"))
    filters = [{"type": "search", "name": "q", "label": "Search", "placeholder": "Search", "value": term}] \
        if conf.get("search") else []
    if conf.get("dates"):
        filters += [{"type": "date", "name": "start", "label": "From", "value": get(request.GET, "start")},
                    {"type": "date", "name": "end", "label": "To", "value": get(request.GET, "end")}]
    columns = [(h, None, "r" if a in conf.get("money", []) else "") for h, a in conf["columns"]]
    first = conf["columns"][0][1] if conf["columns"][0][1] != "image" else conf["columns"][1][1]

    def row(o):
        cells = [cell(o, a, conf) for _, a in conf["columns"]]
        index_ = [a for _, a in conf["columns"]].index(first)
        cells[index_] = link(str(cells[index_].get("muted", "") if isinstance(cells[index_], dict) else cells[index_]),
                             reverse("dashboard:crud_edit", args=[section, o.pk]))
        return cells

    return records(request, active=NAV_KEYS.get(section, section), title=info["title"], queryset=found, columns=columns,
                   row=row, filters=filters, intro=conf.get("intro", ""), size=40,
                   actions=[{"label": f"Add {info['singular']}", "url": reverse("dashboard:crud_new", args=[section]),
                             "icon": "plus"}] if can_add else [])


def edit(request, section, pk=None):
    conf, info, denied = get_section(request, section, "change" if pk else "add")
    if denied:
        return denied
    obj = get_object_or_404(conf["model"], pk=pk) if pk else None
    form_class = conf.get("form") or modelform_factory(conf["model"], fields=conf["fields"], widgets=conf.get("widgets"))
    before = snapshot(obj) if obj else {}
    form = form_class(request.POST or None, request.FILES or None, instance=obj)
    for field in form.fields.values():  # choices that print their parent (categories) in one query
        queryset = getattr(field, "queryset", None)
        if queryset is not None and any(f.name == "parent" and f.is_relation for f in queryset.model._meta.fields):
            field.queryset = queryset.select_related("parent")
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        if conf.get("stamp_user") and not saved.created_by_id:
            saved.created_by = request.user
        saved.save()
        form.save_m2m()
        audit(request, f"{section}_{'edit' if pk else 'add'}"[:40],
              f"{'Edited' if pk else 'Added'} {info['singular']} {saved}", saved, diff(before, snapshot(saved)))
        messages.success(request, "Saved.")
        return redirect("dashboard:crud", section)
    can_delete = obj is not None and request.user.has_perm(permission(conf, "delete"))
    title = str(obj) if obj else f"Add {info['singular']}"
    return page(request, "dashboard/crud_form.html", NAV_KEYS.get(section, section), title, {
        **info, "form": form, "object": obj, "can_delete": can_delete,
        "facts": [(f.replace("_", " ").capitalize(), getattr(obj, f)) for f in conf.get("show", []) if obj]},
        [(info["title"], reverse("dashboard:crud", args=[section])), (title, None)])


def delete(request, section, pk):
    conf, info, denied = get_section(request, section, "delete")
    if denied:
        return denied
    obj = get_object_or_404(conf["model"], pk=pk)
    back = reverse("dashboard:crud_edit", args=[section, pk])
    if request.method == "POST":
        if conf.get("protect_last") and conf["model"].objects.count() == 1:
            messages.error(request, "Keep at least one.")
            return redirect(back)
        label = str(obj)
        try:
            obj.delete()
            audit(request, f"{section}_delete"[:40], f"Deleted {info['singular']} {label}")
            messages.success(request, "Deleted.")
        except ProtectedError:
            messages.error(request, f"“{label}” is still in use, so it cannot be deleted.")
            return redirect(back)
        return redirect("dashboard:crud", section)
    return page(request, "dashboard/confirm_delete.html", NAV_KEYS.get(section, section), f"Delete {obj}", {
        **info, "object": obj, "cancel": back},
        [(info["title"], reverse("dashboard:crud", args=[section])), (str(obj), back), ("Delete", None)])
