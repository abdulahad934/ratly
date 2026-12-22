"""Content Management > Banners & Sliders: one place for every carousel on the storefront.

The hub lists each placement in homepage order with its status and a way to manage it, and shows the homepage in a
desktop and a phone frame (the staff preview, which includes hidden and scheduled slides). Placements that already had
an editor keep it (hero slides: the Banners records; product photos: the product's Photos page; announcement bar:
Store settings; product rails: Product Rails). The new screens here manage the offer popup order, the Shop Collections
tiles and the New Arrivals and Offers rows. Nothing here changes prices, stock or which products are eligible.
"""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.catalog.models import Product
from apps.core import home_sections
from apps.core.models import Banner, ProductRail, ProductRow, ProductRowItem, Showcase, ShowcasePhoto
from apps.core.site import load_settings
from apps.marketing import popup as offer_popup
from apps.marketing.models import Promotion
from apps.marketplace import selectors

from ..access import staff
from ..audit import audit, diff, snapshot
from ..common import page

HUB = ("Banners & Sliders", "dashboard:sliders")
ROW_LIMIT = {ProductRow.Key.NEW: selectors.SHOE_ROW_SIZE, ProductRow.Key.DEALS: selectors.DEALS_SIZE}


def crumbs(*rest):
    return [(HUB[0], reverse(HUB[1])), *rest]


def state(active, starts_at=None, ends_at=None, now=None):
    """(pill kind, label) of something that can be switched off and scheduled."""
    now = now or timezone.now()
    if not active:
        return "off", "Hidden"
    if starts_at and starts_at > now:
        return "scheduled", "Scheduled"
    if ends_at and ends_at <= now:
        return "ended", "Ended"
    return "live", "Live"


# ---------- The hub ----------

def placements(user, on, order):
    """Every carousel of the storefront, in the order shoppers meet them."""
    now = timezone.now()
    position = lambda key: order.index(key) + 1 if key in on else "Section switched off"
    rows = []

    heroes = list(Banner.objects.filter(placement=Banner.Placement.HERO))
    live = [b for b in heroes if state(b.is_active, b.starts_at, b.ends_at, now)[0] == "live"]
    hero_items = [{"name": b.title, "state": state(b.is_active, b.starts_at, b.ends_at, now), "photo": b.image,
                   "href": reverse("dashboard:crud_edit", args=["banners", b.pk])} for b in heroes]
    rows.append({"key": "shop_hero", "name": "Homepage Hero", "position": position("shop_hero"),
                 "summary": f"{len(live)} of {len(heroes)} slide{'s' if len(heroes) != 1 else ''} live",
                 "state": ("live", "Live") if live else ("off", "Nothing live"), "items": hero_items,
                 "manage": reverse("dashboard:crud", args=["banners"]) + "?show=hero", "manage_label": "Manage slides",
                 "add": reverse("dashboard:crud_new", args=["banners"]) if user.has_perm("core.add_banner") else "",
                 "text": "Title, background and phone picture, button and link. Reorder, schedule, show or hide each "
                         "slide; the slide editor previews the desktop and phone crop."})

    promos = list(Promotion.objects.filter(in_popup=True, status__in=[Promotion.Status.RUNNING,
                                                                       Promotion.Status.SCHEDULED])
                  .order_by("popup_order", "ends_at", "pk"))
    shown = offer_popup.slides()
    rows.append({"key": "offer_popup", "name": "Special Offer Popup", "position": "Opens over the page",
                 "summary": f"{len(shown)} offer slide{'s' if len(shown) != 1 else ''} from {len(promos)} sale"
                            f"{'s' if len(promos) != 1 else ''}",
                 "state": ("live", "Live") if shown else ("off", "Nothing to show"),
                 "items": [{"name": p.name, "state": (("live", "Running") if p.status == Promotion.Status.RUNNING
                                                       else ("scheduled", "Scheduled"))} for p in promos],
                 "manage": reverse("dashboard:slider_popup") if user.has_perm("marketing.view_promotion") else "",
                 "manage_label": "Manage the popup",
                 "text": "Opens once on every homepage load, a refresh included. Sales and their products in your order; "
                         "prices and savings come from the running sale."})

    tiles = list(Showcase.objects.prefetch_related("photos"))
    rows.append({"key": "shop_gender", "name": "Shop Collections", "position": position("shop_gender"),
                 "summary": f"{sum(t.is_active for t in tiles)} of {len(tiles)} tiles visible",
                 "state": ("live", "Live") if any(t.is_active for t in tiles) else ("off", "Hidden"),
                 "items": [{"name": t.title, "state": state(t.is_active),
                            "note": (f"{sum(p.is_active for p in t.photos.all())} own photos" if t.photos.all()
                                     else "Automatic product photos") + f", {t.interval} s",
                            "href": reverse("dashboard:showcase", args=[t.pk])} for t in tiles],
                 "manage": reverse("dashboard:showcases"), "manage_label": "Manage tiles",
                 "text": "Sneakers, Men's and Women's tiles: text, link, their own photos in order and their own pace."})

    for key, query, size in ((ProductRow.Key.NEW, selectors.new_query(), selectors.SHOE_ROW_SIZE),
                             (ProductRow.Key.DEALS, selectors.deals_query(), selectors.DEALS_SIZE)):
        row = selectors.row_settings(key)
        shown = selectors.pick(query, row, size)
        chosen = row and row.mode == ProductRow.Mode.CHOSEN
        pace = f"moves every {row.interval} s" if row and row.autoplay else ("still" if row else "moves every 5 s")
        rows.append({"key": key, "name": ProductRow.Key(key).label, "position": position(key),
                     "summary": f"{len(shown)} product{'s' if len(shown) != 1 else ''}, "
                                f"{'chosen by staff' if chosen else 'automatic'}, {pace}",
                     "state": ("live", "Live") if shown else ("off", "Empty, hidden"),
                     "items": [{"name": p.name, "state": ("live", ""), "photo": p.primary_image and p.primary_image.image}
                               for p in shown[:6]],
                     "manage": reverse("dashboard:product_row", args=[key]), "manage_label": "Choose products",
                     "text": "New Arrivals: published footwear marked New arrival." if key == ProductRow.Key.NEW
                             else "Offers: published products with a real sale price."})

    rows.append({"key": "galleries", "name": "Product Galleries", "position": "Every product card and page",
                 "summary": f"{Product.objects.visible().count()} published products", "state": ("live", "Live"),
                 "items": [], "manage": reverse("dashboard:products"), "manage_label": "Open products",
                 "text": "On a product, open Photos to upload, set the cover and drag photos into order. Cards and the "
                         "product page use them, with arrows and swipe; they never move by themselves."})

    lines = [line for line in (load_settings().announcements or "").splitlines() if line.strip()]
    rows.append({"key": "announcements", "name": "Announcement Bar", "position": "Top of every page",
                 "summary": f"{len(lines)} message{'s' if len(lines) != 1 else ''} scrolling",
                 "state": ("live", "Live") if lines else ("off", "Empty, hidden"),
                 "items": [{"name": line, "state": ("live", "")} for line in lines[:4]],
                 "manage": reverse("dashboard:settings") if user.has_perm("dashboard.manage_settings") else "",
                 "manage_label": "Edit in Store settings",
                 "text": "The moving strip of short messages above the header. One message per line."})

    rails = list(ProductRail.objects.all())
    rows.append({"key": "rail", "name": "Product Rails", "position": position("rail"),
                 "summary": f"{sum(r.is_active for r in rails)} of {len(rails)} rails switched on",
                 "state": ("live", "Live") if "rail" in on and any(r.is_active for r in rails) else ("off", "Not shown"),
                 "items": [{"name": r.name, "state": state(r.is_active, r.starts_at, r.ends_at, now)} for r in rails],
                 "manage": reverse("dashboard:rails"), "manage_label": "Manage rails",
                 "text": "Clothes-rail campaigns. The homepage section is switched off; turn it on in Homepage."})
    return rows


@staff("core.view_banner")
def sliders(request):
    s = load_settings()
    order = home_sections.enabled(s.home_sections)
    on = set(order)
    return page(request, "dashboard/sliders.html", "banners", "Banners & Sliders", {
        "placements": placements(request.user, on, order), "hero_autoplay": s.hero_autoplay,
        "can_sections": request.user.has_perm("core.change_banner")}, [(HUB[0], None)])


# ---------- Shop Collections ----------

class ShowcaseForm(forms.ModelForm):
    class Meta:
        model = Showcase
        fields = ["title", "subtitle", "button_text", "link", "dark", "interval", "is_active", "order"]
        widgets = {"interval": forms.NumberInput(attrs={"min": 2, "max": 30})}


class PhotoForm(forms.ModelForm):
    class Meta:
        model = ShowcasePhoto
        fields = ["image", "alt", "order", "is_active"]
        widgets = {"order": forms.NumberInput(attrs={"min": 0, "max": 99, "class": "input--narrow"})}


Photos = forms.inlineformset_factory(Showcase, ShowcasePhoto, form=PhotoForm, extra=2, can_delete=True,
                                     max_num=12, validate_max=True)


@staff("core.view_banner")
def showcases(request):
    tiles = list(Showcase.objects.prefetch_related("photos"))
    for t in tiles:
        t.state, t.state_label = state(t.is_active)
        t.own = [p for p in t.photos.all()]
    return page(request, "dashboard/showcases.html", "banners", "Shop Collections", {"tiles": tiles},
                crumbs(("Shop Collections", None)))


@staff("core.view_banner")
def showcase(request, pk):
    tile = get_object_or_404(Showcase, pk=pk)
    can_save = request.user.has_perm("core.change_banner")
    if request.method == "POST" and not can_save:
        raise PermissionDenied
    before = snapshot(tile)
    before_photos = list(tile.photos.values_list("pk", "order", "is_active"))
    form = ShowcaseForm(request.POST or None, instance=tile)
    photos = Photos(request.POST or None, request.FILES or None, instance=tile, prefix="photos")
    if request.method == "POST" and form.is_valid() and photos.is_valid():
        with transaction.atomic():
            saved = form.save()
            photos.save()
        changes = diff(before, snapshot(saved))
        after_photos = list(saved.photos.values_list("pk", "order", "is_active"))
        if before_photos != after_photos:
            changes["photos"] = (str(len(before_photos)), str(len(after_photos)))
        audit(request, "showcase_edit", f"Edited Shop Collections tile {saved}", saved, changes)
        messages.success(request, "Tile saved. The homepage shows it straight away.")
        return redirect("dashboard:showcase", saved.pk)
    department = next((d for d in selectors_tree() if d["slug"] == tile.key), None)
    return page(request, "dashboard/showcase_form.html", "banners", tile.title, {
        "form": form, "photos": photos, "tile": tile, "can_save": can_save, "department": department},
        crumbs(("Shop Collections", reverse("dashboard:showcases")), (tile.title, None)))


def selectors_tree():
    from apps.marketplace.menu import category_menu
    return category_menu()["tree"]


@require_POST
@staff("core.change_banner")
def showcase_action(request, pk):
    """Show or hide a tile, or move it up or down."""
    tile = get_object_or_404(Showcase, pk=pk)
    action = request.POST.get("action")
    if action == "toggle":
        tile.is_active = not tile.is_active
        tile.save(update_fields=["is_active", "updated_at"])
        audit(request, "showcase_edit", f"{'Showed' if tile.is_active else 'Hid'} Shop Collections tile {tile}", tile,
              {"visible": (not tile.is_active, tile.is_active)})
    elif action in ("up", "down"):
        move(list(Showcase.objects.all()), tile, action)
        audit(request, "showcase_edit", f"Moved Shop Collections tile {tile} {action}", tile)
    return redirect(request.POST.get("back") or "dashboard:showcases")


def move(ordered, obj, action):
    """Swap obj with its neighbour and number the list 0, 1, 2... (only the rows that change are written)."""
    i = ordered.index(obj)
    j = i - 1 if action == "up" else i + 1
    if 0 <= j < len(ordered):
        ordered[i], ordered[j] = ordered[j], ordered[i]
        for n, item in enumerate(ordered):
            if item.order != n:
                type(item).objects.filter(pk=item.pk).update(order=n)


# ---------- New Arrivals and Offers ----------

class RowForm(forms.ModelForm):
    class Meta:
        model = ProductRow
        fields = ["mode", "autoplay", "interval"]
        widgets = {"mode": forms.RadioSelect, "interval": forms.NumberInput(attrs={"min": 2, "max": 30})}


def eligible(key):
    query = selectors.new_query() if key == ProductRow.Key.NEW else selectors.deals_query()
    return query.for_cards()


def positions(post, allowed, limit):
    """[product pk] in the order of the Position boxes of the ticked products (ties: the order on the page)."""
    picked = []
    for n, raw in enumerate(post.getlist("pick")):
        if raw.isdecimal() and int(raw) in allowed and int(raw) not in [pk for _, _, pk in picked]:
            spot = post.get(f"pos_{raw}", "")
            picked.append((int(spot) if spot.isdecimal() else 999, n, int(raw)))
    picked.sort()
    if len(picked) > limit:
        raise forms.ValidationError(f"Choose up to {limit} products.")
    return [pk for _, _, pk in picked]


@staff("core.view_banner")
def product_row(request, key):
    if key not in ProductRow.Key.values:
        raise PermissionDenied
    row, _ = ProductRow.objects.get_or_create(key=key)
    can_save = request.user.has_perm("core.change_banner")
    limit = ROW_LIMIT[key]
    products = list(eligible(key))
    form = RowForm(request.POST or None, instance=row)
    error = ""
    if request.method == "POST":
        if not can_save:
            raise PermissionDenied
        try:
            chosen = positions(request.POST, {p.pk for p in products}, limit)
        except forms.ValidationError as e:
            chosen, error = None, e.messages[0]
        if chosen is not None and form.is_valid():
            if form.cleaned_data["mode"] == ProductRow.Mode.CHOSEN and not chosen:
                error = "Tick at least one product, or choose Automatic."
            else:
                before = snapshot(row)
                before_items = list(row.items.values_list("product_id", flat=True))
                with transaction.atomic():
                    saved = form.save()
                    saved.items.all().delete()  # only the row's own picks; the products stay as they are
                    ProductRowItem.objects.bulk_create(
                        ProductRowItem(row=saved, product_id=pk, order=n) for n, pk in enumerate(chosen))
                changes = diff(before, snapshot(saved))
                if before_items != chosen:
                    changes["products"] = (", ".join(map(str, before_items)), ", ".join(map(str, chosen)))
                audit(request, "product_row_edit", f"Edited the homepage row {saved}", saved, changes)
                messages.success(request, f"{saved} saved. The homepage shows it straight away.")
                return redirect("dashboard:product_row", key)
    order = {item.product_id: n for n, item in enumerate(row.items.all())}
    if request.method == "POST":  # keep what was ticked when the form comes back with an error
        order = {int(pk): n for n, pk in enumerate(request.POST.getlist("pick")) if pk.isdecimal()}
    shown = {p.pk for p in selectors.pick(eligible(key), row, limit)}
    lines = sorted(products, key=lambda p: (p.pk not in order, order.get(p.pk, 0)))
    for p in lines:
        p.picked = p.pk in order
        p.spot = order[p.pk] + 1 if p.picked else ""
        p.on_home = p.pk in shown
    name = ProductRow.Key(key).label
    return page(request, "dashboard/product_row.html", "banners", name, {
        "form": form, "row": row, "lines": lines, "limit": limit, "can_save": can_save, "error": error,
        "rule": ("Published footwear marked “New arrival” (Products > Edit > New arrival)." if key == ProductRow.Key.NEW
                 else "Published products with a sale price lower than the normal price, set by a running sale or on "
                      "the product."),
        "automatic_order": "Slider position on the product (empty first), then the newest."},
        crumbs((name, None)))


# ---------- Special Offer Popup ----------

def popup_choices(promo):
    """The products of a sale that can be in its popup, as the sale page offers them."""
    from .marketing import PopupForm
    return list(PopupForm(instance=promo).fields["popup_products"].queryset)


@staff("marketing.view_promotion")
def slider_popup(request):
    promos = list(Promotion.objects.filter(status__in=[Promotion.Status.RUNNING, Promotion.Status.SCHEDULED])
                  .order_by("-in_popup", "popup_order", "ends_at", "pk").prefetch_related("popup_products"))
    for p in promos:
        p.ordered_products = [pr for pk in offer_popup.ordered(p) for pr in p.popup_products.all() if pr.pk == pk]
    slides = offer_popup.slides()
    return page(request, "dashboard/slider_popup.html", "banners", "Special Offer Popup", {
        "promos": promos, "in_popup": [p for p in promos if p.in_popup], "slides": slides,
        "can_save": request.user.has_perm("marketing.change_promotion"), "limit": Promotion.POPUP_LIMIT},
        crumbs(("Special Offer Popup", None)))


@require_POST
@staff("marketing.change_promotion")
def slider_popup_move(request, pk):
    """Move a sale up or down among the sales in the popup."""
    promo = get_object_or_404(Promotion, pk=pk, in_popup=True)
    ordered = list(Promotion.objects.filter(in_popup=True, status__in=[Promotion.Status.RUNNING,
                                                                        Promotion.Status.SCHEDULED])
                   .order_by("popup_order", "ends_at", "pk"))
    action = request.POST.get("action")
    i = ordered.index(promo)
    j = i - 1 if action == "up" else i + 1
    if action in ("up", "down") and 0 <= j < len(ordered):
        ordered[i], ordered[j] = ordered[j], ordered[i]
        for n, p in enumerate(ordered):
            if p.popup_order != n:
                Promotion.objects.filter(pk=p.pk).update(popup_order=n)  # never save(): it writes every field
        audit(request, "promotion_popup", f"Moved sale {promo.name} {action} in the homepage offer popup", promo)
    return redirect("dashboard:slider_popup")


@staff("marketing.change_promotion")
def slider_popup_sale(request, pk):
    """Which products of one sale are in the popup, in which order, and whether the sale is in the popup at all."""
    promo = get_object_or_404(Promotion, pk=pk, status__in=[Promotion.Status.RUNNING, Promotion.Status.SCHEDULED])
    choices = popup_choices(promo)
    error = ""
    if request.method == "POST":
        try:
            chosen = positions(request.POST, {p.pk for p in choices}, Promotion.POPUP_LIMIT)
        except forms.ValidationError as e:
            chosen, error = None, e.messages[0]
        if chosen is not None:
            was = (promo.in_popup, offer_popup.ordered(promo))
            with transaction.atomic():
                in_popup = request.POST.get("in_popup") == "on"
                Promotion.objects.filter(pk=promo.pk).update(in_popup=in_popup, popup_sequence=chosen)
                promo.popup_products.set(chosen)
            promo.refresh_from_db()
            audit(request, "promotion_popup", f"Homepage offer popup for sale {promo.name}: "
                  f"{'on' if promo.in_popup else 'off'}, {len(chosen)} product(s) in order", promo,
                  {"popup": (f"{'on' if was[0] else 'off'}: {was[1]}", f"{'on' if in_popup else 'off'}: {chosen}")})
            messages.success(request, "Homepage offer popup saved.")
            return redirect("dashboard:slider_popup")
    order = {pk: n for n, pk in enumerate(offer_popup.ordered(promo))}
    if request.method == "POST":
        order = {int(pk): n for n, pk in enumerate(request.POST.getlist("pick")) if pk.isdecimal()}
    by_pk = {p.pk: p for p in Product.objects.filter(pk__in=[c.pk for c in choices]).for_cards()}
    lines = sorted((by_pk.get(c.pk, c) for c in choices), key=lambda p: (p.pk not in order, order.get(p.pk, 0), p.name))
    for p in lines:
        p.picked = p.pk in order
        p.spot = order[p.pk] + 1 if p.picked else ""
        p.ready = offer_popup.qualifies(p) if promo.status == Promotion.Status.RUNNING else None
    return page(request, "dashboard/slider_popup_sale.html", "banners", f"Popup: {promo.name}", {
        "promo": promo, "lines": lines, "limit": Promotion.POPUP_LIMIT, "error": error,
        "in_popup": promo.in_popup if request.method != "POST" else request.POST.get("in_popup") == "on"},
        crumbs(("Special Offer Popup", reverse("dashboard:slider_popup")), (promo.name, None)))
