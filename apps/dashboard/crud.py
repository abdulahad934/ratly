"""List / add / edit / delete screens for the simpler tables."""
from datetime import date

from django import forms
from django.contrib import messages
from django.db.models import Count, F, ProtectedError, Q
from django.db.models.functions import Coalesce
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import Truncator
from django.views.decorators.http import require_POST

from apps.accounts.models import CustomerGroup
from apps.catalog.models import Brand, Category, Collection, Color, Review, Size, SizeChart
from apps.core.models import Banner, ContactMessage, GalleryImage, NewsletterSubscriber, Page, SeoPage
from apps.finance.models import Expense
from apps.orders.models import Coupon
from apps.stock.models import Supplier, Warehouse

from .access import check_staff
from .audit import audit, diff, snapshot
from .common import badge, crud_url, image, link, money, muted, page, records, switch, tab, tabs_for
from .filters import date_range, get
from .forms import SizeChartForm


def date_time():
    return forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


def window_state(starts, ends, on, now=None):
    """Where a scheduled thing stands right now: (css, label)."""
    now = now or timezone.now()
    if not on:
        return "off", "Off"
    if starts and starts > now:
        return "scheduled", "Scheduled"
    if ends and ends <= now:
        return "ended", "Ended"
    return "live", "Live"


def schedule(obj):
    """The state with the dates that explain it."""
    css, label = window_state(obj.starts_at, obj.ends_at, obj.is_active)
    return badge(css, label)


def discount(coupon):
    return f"{coupon.value:g}%" if coupon.kind == "percent" else money(coupon.value)


def uses(coupon):
    return f"{coupon.used_count} of {coupon.usage_limit}" if coupon.usage_limit else coupon.used_count


def price_rule(coupon):
    return money(coupon.min_order) if coupon.min_order else muted("None")


def collection_size(collection):
    """Products picked one by one; whole categories are named separately."""
    picked, whole = collection.products.count(), collection.categories.count()
    return f"{picked} picked" + (f", {whole} categor{'y' if whole == 1 else 'ies'}" if whole else "")


def stars_cell(review):
    return {"stars": review.rating}


def purchase_cell(review):
    return "Verified purchase" if review.verified else "No completed purchase: not shown"


def short_body(review):
    return Truncator(review.body).chars(90)


def review_tabs(params, model):
    counts = model.objects.aggregate(waiting=Count("pk", filter=Q(is_approved=False)), shown=Count("pk", filter=Q(is_approved=True)))
    return tabs_for(params, "show", [("", "All", counts["waiting"] + counts["shown"]),
                                     ("waiting", "To approve", counts["waiting"]), ("shown", "Published", counts["shown"])])


def contact_tabs(params, model):
    counts = model.objects.aggregate(waiting=Count("pk", filter=Q(is_handled=False)), done=Count("pk", filter=Q(is_handled=True)))
    return tabs_for(params, "show", [("", "All", counts["waiting"] + counts["done"]),
                                     ("waiting", "To answer", counts["waiting"]), ("done", "Handled", counts["done"])])


def banner_tabs(params, model):
    counts = dict(model.objects.order_by().values_list("placement").annotate(n=Count("pk")))
    return tabs_for(params, "show", [("", "All", sum(counts.values())), *(
        (value, label, counts.get(value, 0)) for value, label in Banner.Placement.choices)])


def option_tabs(params, model):
    """Sizes and colours share one menu item."""
    return [tab("Sizes", crud_url("sizes"), model is Size, Size.objects.count()),
            tab("Colours", crud_url("colours"), model is Color, Color.objects.count())]


# columns: (heading, attribute or function of the record). search: fields for the search box. switch: the on/off field
# that can be changed straight from the list. tabs + only: tabs above the list and what each one shows. count: a related
# name counted as obj.total. side: wide tables open the record in the side panel instead of next to the list.
SECTIONS = {
    "categories": {"model": Category, "columns": [("Name", "name"), ("Products", "total"), ("Visible", "is_active")],
                   "switch": "is_active", "count": "products", "tree": True, "size": 500,
                   "fields": ["name", "parent", "menu_label", "group", "style", "description", "image", "menu_image",
                              "is_trending", "is_active", "needs_size", "order", "slug", "seo_title", "seo_description"],
                   "order_by": [Coalesce("parent__order", "order"), F("parent").asc(nulls_first=True), "order", "name"],
                   "search": ["name", "parent__name"], "related": ["parent"],
                   "intro": "The shop shows a category once it has a published product, so the full list can be prepared "
                            "here. Shop by Category on the homepage shows subcategories with a photo, in Order; to "
                            "choose them yourself, tick Trending (at most 24). A category without its own Photo uses "
                            "a photo of one of its products. Style family feeds the Style filter and the homepage "
                            "rows such as Sandals."},
    "brands": {"model": Brand, "columns": [("Name", "name"), ("Products", "total"), ("Order", "order")], "count": "products",
               "fields": ["name", "description", "order", "slug"], "search": ["name"], "permission": "size"},
    "size-guides": {"model": SizeChart, "form": SizeChartForm, "permission": "size",
                    "columns": [("Name", "name"), ("Brand", "brand"), ("Department", "department"),
                                ("UK sizes", "has_uk"), ("Foot length", "has_cm"), ("General", "is_general"),
                                ("Visible", "is_active")],
                    "switch": "is_active", "related": ["brand", "department"], "search": ["name", "brand__name"],
                    "intro": "EU and UK sizes with the foot length in centimetres. Use the conversions supplied for the "
                             "brand or model. A product uses the guide chosen on its own page, or else its brand's. "
                             "Products without one are listed under Products > Needs review."},
    "sizes": {"model": Size, "tabs": option_tabs, "columns": [("Name", "name"), ("Order", "order")], "fields": ["name", "order"],
              "search": ["name"]},
    "colours": {"model": Color, "tabs": option_tabs, "columns": [("Name", "name"), ("Colour", "hex_code")], "fields": ["name", "hex_code"],
                "widgets": {"hex_code": forms.TextInput(attrs={"type": "color"})}, "search": ["name"]},
    "coupons": {"model": Coupon, "columns": [("Code", "code"), ("Discount", discount), ("Minimum order", price_rule),
                                             ("Used", uses), ("Ends", "ends_at"), ("Status", schedule), ("On", "is_active")],
                "switch": "is_active",
                "fields": ["code", "kind", "value", "min_order", "max_discount", "starts_at", "ends_at", "usage_limit",
                           "once_per_customer", "is_active"],
                "widgets": {"starts_at": date_time(), "ends_at": date_time()}, "search": ["code"],
                "intro": "Coupon results (orders and sales) are in Reports > Campaigns."},
    "banners": {"model": Banner, "columns": [("Banner", "title"), ("Place", "get_placement_display"), ("Status", schedule),
                                             ("From", "starts_at"), ("Until", "ends_at"), ("Visible", "is_active")],
                "switch": "is_active", "photo": "image", "order_by": ["placement", "order", "id"], "move": "placement",
                "tabs": banner_tabs, "only": lambda show: Q(placement=show), "side": True,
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
    "collections": {"model": Collection, "columns": [("Name", "name"), ("Products", collection_size), ("On homepage", "is_featured")],
                    "photo": "image", "switch": "is_featured",
                    "fields": ["name", "description", "image", "categories", "products", "is_featured", "order", "slug",
                               "seo_title", "seo_description"],
                    "widgets": {"products": forms.CheckboxSelectMultiple, "categories": forms.CheckboxSelectMultiple},
                    "search": ["name"],
                    "intro": "A collection holds every product of the categories you tick, plus the products you tick one "
                             "by one. It appears in the shop menu as soon as it has a published product."},
    "gallery": {"model": GalleryImage, "columns": [("Description", "alt_text"), ("Visible", "is_active")], "photo": "image", "switch": "is_active",
                "fields": "__all__"},
    "reviews": {"model": Review, "columns": [("Product", "product"), ("Customer", "user"), ("Rating", stars_cell),
                                             ("Review", short_body), ("Purchase", purchase_cell),
                                             ("Published", "is_approved")], "prepare": lambda found: found.with_purchase(),
                "switch": "is_approved", "tabs": review_tabs, "only": lambda show: Q(is_approved=show == "shown"),
                "intro": "A published review appears on the shop when its customer has a delivered order of that product that was "
                         "not returned or refunded. Customers can review only what they "
                         "bought, so check the text and switch it on.",
                "fields": ["is_approved"], "show": ["product", "user", "rating", "title", "body"], "no_add": True,
                "search": ["body", "product__name"], "related": ["product", "user"]},
    "messages": {"model": ContactMessage, "columns": [("From", "name"), ("Subject", "subject"), ("Date", "created_at"),
                                                      ("Handled", "is_handled")], "title": "Contact messages",
                 "switch": "is_handled", "tabs": contact_tabs, "only": lambda show: Q(is_handled=show == "done"),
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
                                                 ("Active", "is_active")], "switch": "is_active",
                  "fields": ["name", "contact_person", "phone", "email", "address", "notes", "is_active"],
                  "search": ["name", "contact_person", "phone"]},
    "expenses": {"model": Expense, "columns": [("Date", "spent_on"), ("Category", "get_category_display"),
                                               ("Description", "description"), ("Paid with", "get_paid_with_display"),
                                               ("Amount", "amount")],
                 "fields": ["spent_on", "category", "description", "amount", "paid_with", "reference", "receipt"],
                 "widgets": {"spent_on": forms.DateInput(attrs={"type": "date"})}, "search": ["description", "reference"],
                 "side": True, "dates": "spent_on", "money": ["amount"], "stamp_user": True,
                 "intro": "Running costs for the profit and loss report. Courier charges per parcel are counted "
                          "automatically from Shipments, so do not add them here."},
    "pages": {"model": Page, "columns": [("Page", "get_slug_display"), ("Title", "title"), ("Published", "is_published"),
                                         ("Updated", "updated_at")], "switch": "is_published", "side": True,
              "fields": ["slug", "title", "body", "is_published"],
              "widgets": {"body": forms.Textarea(attrs={"rows": 22})},
              "intro": "Write your own About, Privacy, Returns, Delivery and Terms pages. Until a page is published "
                       "here, the shop shows its built-in text. Leave a blank line between paragraphs; start a line "
                       "with ## for a heading and - for a list."},
    "seo-pages": {"model": SeoPage, "columns": [("Page", "name"), ("Address", "path"), ("Title", "title"),
                                                ("Description", "description"), ("Updated", "updated_at")],
                  "side": True, "search": ["name", "path", "title"], "order_by": ["path"],
                  "fields": ["name", "path", "title", "description"],
                  "widgets": {"description": forms.Textarea(attrs={"rows": 3, "maxlength": 160})},
                  "intro": "The title and description Google shows for shop pages that have no record of their own, "
                           "such as New Arrivals, Sale or Delivery. Leave a field empty to use the automatic text. "
                           "Products, categories and collections have their own search fields on their edit pages; "
                           "the homepage's are in Store settings. Keep titles under 60 characters and descriptions "
                           "under 155 so Google shows them whole."},
    "customer-groups": {"model": CustomerGroup, "columns": [("Name", "name"), ("Description", "description")],
                        "fields": ["name", "description"], "search": ["name"],
                        "intro": "Groups such as VIP or Wholesale. Add customers to them from each customer's page. "
                                 "A group named VIP counts towards the VIP segment."},
}
NAV_KEYS = {"customer-groups": "groups", "messages": "contact", "seo-pages": "seo"}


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
    info = {"section": name, "title": section.get("title") or meta.verbose_name_plural.capitalize(), "singular": meta.verbose_name,
            "no_add": section.get("no_add")}
    return section, info, denied


def cell(obj, attribute, conf, name="", may_switch=False):
    if callable(attribute):
        return attribute(obj)
    value = getattr(obj, attribute)
    if attribute == conf.get("switch") and may_switch:
        return switch(reverse("dashboard:crud_switch", args=[name, obj.pk]), value,
                      f"{conf['model']._meta.get_field(attribute).verbose_name.capitalize()}: {obj}")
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
    if conf.get("prepare"):
        found = conf["prepare"](found)
    term = get(request.GET, "q")
    if term and conf.get("search"):
        query = Q()
        for field in conf["search"]:
            query |= Q(**{f"{field}__icontains": term})
        found = found.filter(query)
    if conf.get("dates"):
        found = date_range(found, request.GET, conf["dates"])
    show, tabs = get(request.GET, "show"), conf["tabs"](request.GET, model) if conf.get("tabs") else []
    if show and conf.get("only"):
        found = found.filter(conf["only"](show))
    if conf.get("count"):
        found = found.annotate(total=Count(conf["count"], distinct=True))
    can_change = request.user.has_perm(permission(conf, "change"))
    can_add = not conf.get("no_add") and request.user.has_perm(permission(conf, "add"))
    filters = [{"type": "search", "name": "q", "label": "Search", "placeholder": "Search", "value": term}] \
        if conf.get("search") else []
    if conf.get("dates"):
        filters += [{"type": "date", "name": "start", "label": "From", "value": get(request.GET, "start")},
                    {"type": "date", "name": "end", "label": "To", "value": get(request.GET, "end")}]
    if show:
        filters.append({"type": "hidden", "name": "show", "value": show})
    columns = [(h, None, "r" if a in conf.get("money", []) else "") for h, a in conf["columns"]]
    tree = conf.get("tree") and not term
    parents = set(model.objects.exclude(parent=None).values_list("parent_id", flat=True)) if tree else set()
    below = dict(model.objects.exclude(parent=None).order_by().values_list("parent").annotate(
        n=Count(conf["count"]))) if tree else {}
    moving = conf.get("move") and can_change and not term
    edges = {}
    if moving:  # the first and last record of each group cannot move further
        for pk, group in found.values_list("pk", conf["move"]):
            edges.setdefault(group, [pk, pk])[1] = pk
        columns.append(("Order", None, ""))

    def row(o):
        if o.pk in below:
            o.total += below[o.pk]  # a main category counts the products of its subcategories
        cells = [cell(o, a, conf, section, can_change) for _, a in conf["columns"]]
        first = cells[0]
        text = first.get("muted", "") if isinstance(first, dict) else date_text(first)
        note = o.group if tree and o.parent_id else str(o.parent) if conf.get("tree") and o.parent_id else ""
        cells[0] = link(str(text), reverse("dashboard:crud_edit", args=[section, o.pk]), panel=can_change, sub=note,
                        image=(getattr(o, conf["photo"]) or "") if conf.get("photo") else None)
        if tree:
            cells[0]["tree"] = o.pk if o.pk in parents else ""
        if moving:
            group = getattr(o, conf["move"])
            cells.append({"move": reverse("dashboard:crud_move", args=[section, o.pk]), "label": str(o),
                          "first": o.pk == edges[group][0], "last": o.pk == edges[group][1]})
        return cells

    def attrs(o):
        if not tree:
            return {}
        return {"data-depth": "1", "data-parent": o.parent_id, "hidden": "hidden"} if o.parent_id else {"data-depth": "0"}

    return records(request, active=NAV_KEYS.get(section, section), title=info["title"], queryset=found, columns=columns,
                   row=row, filters=filters, intro=conf.get("intro", ""), size=conf.get("size", 40), tabs=tabs, attrs=attrs,
                   dock=not conf.get("side") and can_change,
                   actions=[{"label": f"Add {info['singular']}", "url": reverse("dashboard:crud_new", args=[section]),
                             "icon": "plus", "panel": True}] if can_add else [])


def date_text(value):
    return date_format(value, "j M Y") if isinstance(value, date) else value


@require_POST
def flip(request, section, pk):
    """Change the on/off field shown as a switch in the list."""
    conf, info, denied = get_section(request, section, "change")
    if denied:
        return denied
    if not conf.get("switch"):
        raise Http404
    obj = get_object_or_404(conf["model"], pk=pk)
    field = conf["switch"]
    value = not getattr(obj, field)
    setattr(obj, field, value)
    obj.save(update_fields=[field])
    label = conf["model"]._meta.get_field(field).verbose_name
    audit(request, f"{section}_edit"[:40], f"{info['singular'].capitalize()} {obj}: {label} {'on' if value else 'off'}", obj,
          {field: (not value, value)})
    messages.success(request, f"{obj}: {label} is {'on' if value else 'off'}."[:200])
    return redirect("dashboard:crud", section)


@require_POST
def move(request, section, pk):
    """Move a record one place up or down among the others of its group (banners of one place on the website)."""
    conf, info, denied = get_section(request, section, "change")
    if denied:
        return denied
    if not conf.get("move"):
        raise Http404
    obj = get_object_or_404(conf["model"], pk=pk)
    group = {conf["move"]: getattr(obj, conf["move"])}
    ordered = list(conf["model"].objects.filter(**group).order_by("order", "id"))
    i = ordered.index(obj)
    j = i + (-1 if request.POST.get("move") == "up" else 1)
    if 0 <= j < len(ordered):
        ordered[i], ordered[j] = ordered[j], ordered[i]
        for n, other in enumerate(ordered):
            if other.order != n:
                other.order = n
                other.save(update_fields=["order"])
        audit(request, f"{section}_edit"[:40], f"Moved {info['singular']} {obj} {'up' if j < i else 'down'}", obj)
    return redirect("dashboard:crud", section)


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
