import csv
import io
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import product as combinations

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Prefetch, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.catalog.models import (COUNTRIES, Brand, Category, Color, Inventory, PriceTier, Product, ProductImage,
                                 ProductVariant, Size)
from apps.stock import services as stock

from ..access import staff
from ..audit import audit, diff, snapshot
from ..barcode import code128_svg
from ..common import page, tabs_for
from ..exports import respond
from ..filters import get, paginate, product_filter, sorted_by
from ..forms import Certificates, ProductForm, Shipping, Specs, Tiers, Variants

SORTS = {"name": "name", "price": "price", "created": "created_at", "stock": "units", "sku": "sku"}
AUDITED = ["name", "sku", "barcode", "category", "price", "discount_price", "cost_price", "status",
           "is_featured", "is_new_arrival", "is_bestseller", "slider_order", "seo_title", "seo_description", "moq",
           "unit", "dropshipping", "buyer_protection", "sample_price", "sample_max_quantity", "ships_from",
           "ships_from_city", "dispatch_days", "video", "brand", "style", "upper_material", "lining", "sole_material",
           "closure", "cut", "made_in", "size_chart"]
# Tables edited on the product form. Each is saved only when the form sent it (older forms and scripts keep them).
TABLES = [("specs", Specs, "specifications"), ("certs", Certificates, "certifications"),
          ("shipping", Shipping, "shipping options")]


def category_choices():
    return [(c.pk, str(c)) for c in Category.objects.select_related("parent").order_by("parent__order", "order", "name")]


@staff("catalog.view_product")
def products(request):
    found = product_filter(Product.objects.all(), request.GET).select_related("category__parent")
    if "units" not in found.query.annotations:
        found = found.annotate(units=Sum("variants__inventory__quantity"))
    found = found.prefetch_related(Prefetch("images", ProductImage.objects.order_by("order", "id")))
    found, sort = sorted_by(found, request.GET, SORTS, ["-created_at", "-id"])
    if fmt := get(request.GET, "export"):
        if not request.user.has_perm("dashboard.export_data"):
            raise PermissionDenied
        response = respond(request, "dataset", "products", request.GET.dict(), fmt)
        if response is None:
            messages.info(request, "The file is large, so it is being prepared. It will appear under Downloads.")
            return redirect("dashboard:downloads")
        return response
    per_status = dict(Product.objects.order_by().values_list("status").annotate(n=Count("pk")))
    return page(request, "dashboard/products.html", "products", "Products", {
        "tabs": tabs_for(request.GET, "status", [("", "All", sum(per_status.values())), *(
            (v, label, per_status.get(v, 0)) for v, label in Product.Status.choices)]),
        "page": paginate(found, request.GET), "sort": sort, "statuses": Product.Status.choices,
        "categories": category_choices(), "params": request.GET,
        "show_costs": request.user.has_perm("dashboard.view_finance"),
        "can_export": request.user.has_perm("dashboard.export_data")}, [("Products", None)])


@staff("catalog.view_product")
def needs_review(request):
    """Shoes with missing photos, sizes, size guide, stock or facts, and demo entries still waiting for real data."""
    from apps.catalog.review import KINDS, issues, to_review
    costs = request.user.has_perm("dashboard.view_finance")
    kind = get(request.GET, "kind")
    rows, counts, total = [], {}, 0
    for product in to_review():
        every = list(issues(product, costs))
        total += bool(every)
        for key in {key for key, _ in every}:
            counts[key] = counts.get(key, 0) + 1
        found = [text for key, text in every if not kind or key == kind]
        if found:
            rows.append((product, found))
    return page(request, "dashboard/needs_review.html", "needs_review", "Needs review", {
        "page": paginate(rows, request.GET), "kind": kind, "total": len(rows),
        "tabs": tabs_for(request.GET, "kind", [("", "All", total), *(
            (key, label, counts.get(key, 0)) for key, label in KINDS if costs or key != "cost")])},
        [("Products", reverse("dashboard:products")), ("Needs review", None)])


def whole_number(value):
    value = (value or "").strip()
    return int(value) if value.isascii() and value.isdecimal() and len(value) < 7 else None


def save_stock(post, inventories, user):
    """Typed stock is applied as a difference, so sales made meanwhile are not overwritten."""
    for inventory in inventories:
        old, new = whole_number(post.get(f"old-{inventory.pk}")), whole_number(post.get(f"stock-{inventory.pk}"))
        if old is None or new is None or old == new:
            continue
        stock.change_total(inventory.variant, new - old, user, note="Edited on the product page")


def sync_variants(product, sizes, colors, initial, user):
    """Make the product's options match the ticked sizes and colours.

    Products with other options (storage, model...) are managed on the Options page instead."""
    if product.variants.exclude(options_key="").exists():
        return
    wanted = set(combinations(sizes or [None], colors or [None]))
    for variant in product.variants.select_related("size", "color"):
        if (variant.size, variant.color) in wanted:
            wanted.remove((variant.size, variant.color))
        else:
            variant.delete()
    for size, color in wanted:
        variant = ProductVariant.objects.create(product=product, size=size, color=color)
        if initial:
            stock.adjust(variant, initial, stock.R.OPENING, user=user, note="New option")


def stock_matrix(inventories):
    """Stock as a table of sizes by colours: {"colors": [...], "rows": [(size, [stock record or None])]}."""
    by_pair = {(i.variant.size, i.variant.color): i for i in inventories}
    sizes = sorted({s for s, _ in by_pair}, key=lambda s: (s.order, s.name) if s else (-1, ""))
    colors = sorted({c for _, c in by_pair}, key=lambda c: c.name if c else "")
    if not by_pair or (sizes == [None] and colors == [None]):
        return None
    return {"colors": colors, "rows": [(size, [by_pair.get((size, color)) for color in colors]) for size in sizes]}


def product_edit(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    before = snapshot(product, AUDITED) if product else {}
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    show_costs = request.user.has_perm("dashboard.view_finance")
    if not show_costs:
        del form.fields["cost_price"]  # never sent to people without finance access, and never changed by them
    # A post without the tier table (an older form or a script) leaves the tiers as they are.
    sent_tiers = request.method == "POST" and "tiers-TOTAL_FORMS" in request.POST
    tiers = Tiers(request.POST if sent_tiers else None, instance=product or Product(), prefix="tiers")
    before_tiers = [(t.min_quantity, str(t.price)) for t in product.tiers] if product else []
    tables = {}
    for prefix, formset, _ in TABLES:
        sent = request.method == "POST" and f"{prefix}-TOTAL_FORMS" in request.POST
        tables[prefix] = (formset(request.POST if sent else None, request.FILES if sent else None,
                                  instance=product or Product(), prefix=prefix), sent)
    if request.method == "POST":
        valid = form.is_valid()
        valid = all([table.is_valid() for table, sent in tables.values() if sent]) and valid
        # The tiers are checked against the MOQ and price typed in this same form.
        tiers.moq = form.cleaned_data.get("moq") or 1 if valid else 1
        price = (form.cleaned_data.get("discount_price") or form.cleaned_data.get("price")) if valid else None
        tiers.base_price = price
        valid = (tiers.is_valid() if sent_tiers else True) and valid
    else:
        valid = False
    if valid:
        data = form.cleaned_data
        changes_extra = []
        with transaction.atomic():
            product = form.save()
            if sent_tiers:
                tiers.instance = product
                tiers.save()
            for prefix, _, label in TABLES:
                table, sent = tables[prefix]
                if sent and table.has_changed():
                    table.instance = product
                    table.save()
                    changes_extra.append(label)
            save_stock(request.POST, Inventory.objects.filter(variant__product=product).select_related("variant"),
                       request.user)
            sync_variants(product, list(data["sizes"]), list(data["colors"]), data["new_stock"], request.user)
            for image in product.images.all():
                if f"delete-image-{image.pk}" in request.POST:
                    image.delete()
                    continue
                order = whole_number(request.POST.get(f"order-image-{image.pk}"))
                if order is not None and order < 1000 and order != image.order:
                    image.order = order
                    image.save(update_fields=["order"])
            last = max((i.order for i in product.images.all()), default=0)
            for n, upload in enumerate(data["new_images"], 1):
                ProductImage.objects.create(product=product, image=upload, alt_text=product.name, order=last + n)
            changes = diff(before, snapshot(product, AUDITED))
            after_tiers = [(t.min_quantity, str(t.price)) for t in PriceTier.objects.filter(product=product)]
            if after_tiers != before_tiers:
                changes["price tiers"] = (", ".join(f"{q}+ at {p}" for q, p in before_tiers),
                                          ", ".join(f"{q}+ at {p}" for q, p in after_tiers))
            for label in changes_extra:
                changes[label] = ("", "changed")
            audit(request, "product_edit" if pk else "product_add",
                  f"{'Edited' if pk else 'Added'} product {product.name}", product, changes)
        messages.success(request, f"{product.name} was saved.")
        return redirect("dashboard:product", product.pk)
    inventories = Inventory.objects.filter(variant__product=product).select_related(
        "variant__size", "variant__color", "variant__product") if product else []
    title = product.name if product else "Add product"
    return page(request, "dashboard/product_form.html", "products" if product else "product_new", title, {
        "matrix": stock_matrix(inventories) if product and not product.uses_options else None,
        "form": form, "tiers": tiers, "product": product, "inventories": inventories, "show_costs": show_costs,
        "tables_wrong": request.method == "POST",
        "specs": tables["specs"][0], "certs": tables["certs"][0], "shipping": tables["shipping"][0],
        "uses_options": product.uses_options if product else False,
        "barcode": code128_svg(product.barcode or product.sku, height=44) if product else ""},
        [("Products", reverse("dashboard:products")), (title, None)])


@staff("catalog.change_product")
def product_variants(request, pk):
    """All purchasable options of a product: colour, size and other options (storage, model, package...),
    each with its own SKU, price difference, photo and stock."""
    product = get_object_or_404(Product.objects.prefetch_related("images"), pk=pk)
    queryset = product.variants.select_related("color", "size", "inventory", "image")
    formset = Variants(request.POST or None, queryset=queryset, product=product, prefix="v")
    can_stock = request.user.has_perm("catalog.change_inventory")
    if request.method == "POST" and formset.is_valid():
        changed = []
        try:
            with transaction.atomic():
                for form in formset.forms:
                    if not form.has_changed() and form.instance.pk is None:
                        continue
                    if form.cleaned_data.get("DELETE"):
                        if form.instance.pk:
                            changed.append(f"removed {form.instance.label or 'standard option'}")
                            form.instance.delete()
                        continue
                    variant = form.save(commit=False)
                    variant.product = product
                    variant.attributes = form.cleaned_data["other"]
                    new = variant.pk is None
                    variant.save()
                    stock_now = form.cleaned_data.get("stock")
                    if can_stock and stock_now is not None:
                        if new and stock_now:
                            stock.adjust(variant, stock_now, stock.R.OPENING, user=request.user, note="New option")
                        elif not new:
                            old = form.cleaned_data.get("old_stock")
                            if old is not None and old != stock_now:
                                stock.change_total(variant, stock_now - old, request.user,
                                                   note="Edited on the options page")
                    if new or form.has_changed():
                        changed.append(f"{'added' if new else 'changed'} {variant.label or 'standard option'}")
        except IntegrityError:
            messages.error(request, "Two options have the same colour, size and other options.")
        else:
            if changed:
                audit(request, "product_edit", f"Edited options of {product.name}", product,
                      {"options": ("", "; ".join(changed)[:900])})
            messages.success(request, "Options saved." if changed else "Nothing was changed.")
            return redirect("dashboard:product_variants", pk)
    return page(request, "dashboard/product_variants.html", "products", f"Options of {product.name}", {
        "product": product, "formset": formset, "can_stock": can_stock, "product_tab": "variants"},
        [("Products", reverse("dashboard:products")), (product.name, reverse("dashboard:product", args=[pk])),
         ("Options", None)])


product_new = staff("catalog.add_product")(product_edit)
product_change = staff("catalog.change_product")(product_edit)


@staff("catalog.delete_product")
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == "POST":
        name = product.name
        product.delete()
        audit(request, "product_delete", f"Deleted product {name}")
        messages.success(request, "Product deleted. Past orders keep their own record of it.")
        return redirect("dashboard:products")
    return page(request, "dashboard/confirm_delete.html", "products", f"Delete {product.name}", {
        "object": product, "singular": "product", "cancel": reverse("dashboard:product", args=[pk]),
        "alternative": "Archiving hides the product but keeps its history. Use Status: Archived instead."},
        [("Products", reverse("dashboard:products")), (product.name, reverse("dashboard:product", args=[pk])),
         ("Delete", None)])


@require_POST
@staff("catalog.add_product")
def product_duplicate(request, pk):
    original = get_object_or_404(Product.objects.prefetch_related("images", "variants"), pk=pk)
    with transaction.atomic():
        copy = Product.objects.get(pk=pk)
        copy.pk = copy.id = None
        copy.slug = ""
        copy.name = f"{original.name} (copy)"[:150]
        copy.status = Product.Status.DRAFT
        base, n = f"{original.sku}-COPY"[:36], 1
        copy.sku = base
        while Product.objects.filter(sku=copy.sku).exists():
            n += 1
            copy.sku = f"{base}{n}"
        copy.barcode = ""
        copy.save()
        for image in original.images.all():  # the same stored photo is shared, not copied
            ProductImage.objects.create(product=copy, image=image.image.name, alt_text=image.alt_text, order=image.order)
        for v in original.variants.all():
            ProductVariant.objects.create(product=copy, size_id=v.size_id, color_id=v.color_id,
                                          attributes=v.attributes, price_adjustment=v.price_adjustment)
    audit(request, "product_duplicate", f"Duplicated {original.name}", copy)
    messages.success(request, "Copy created as a draft with no stock. Check it, then set it to Active.")
    return redirect("dashboard:product", copy.pk)


BULK = {"active": "Set active", "draft": "Set draft (hidden)", "archived": "Archive", "featured_on": "Mark featured",
        "featured_off": "Remove featured", "new_on": "Mark new arrival", "new_off": "Remove new arrival",
        "best_on": "Mark bestseller", "best_off": "Remove bestseller", "category": "Move to category",
        "price": "Change price by %", "no_discount": "Remove discount price"}


@require_POST
@staff("catalog.change_product")
def products_bulk(request):
    ids = [i for i in request.POST.getlist("ids") if i.isdecimal()][:500]
    action = request.POST.get("action", "")
    found = Product.objects.filter(pk__in=ids)
    if not ids or action not in BULK:
        messages.error(request, "Select products and an action.")
        return redirect(request.POST.get("next") or "dashboard:products")
    flags = {"featured": "is_featured", "new": "is_new_arrival", "best": "is_bestseller"}
    with transaction.atomic():
        if action in Product.Status.values:
            count = found.update(status=action)
        elif action.endswith(("_on", "_off")):
            count = found.update(**{flags[action.split("_")[0]]: action.endswith("_on")})
        elif action == "no_discount":
            count = found.update(discount_price=None)
        elif action == "category":
            category = Category.objects.filter(pk=request.POST.get("category", "")).first()
            if category is None:
                messages.error(request, "Choose the category.")
                return redirect(request.POST.get("next") or "dashboard:products")
            count = found.update(category=category)
        else:
            try:
                percent = Decimal(request.POST.get("percent", ""))
                if not -90 <= percent <= 500:
                    raise InvalidOperation
            except InvalidOperation:
                messages.error(request, "Enter a percentage between -90 and 500.")
                return redirect(request.POST.get("next") or "dashboard:products")
            count = 0
            for p in found.select_for_update():
                p.price = max(Decimal(1), (p.price * (100 + percent) / 100).quantize(Decimal("1"), ROUND_HALF_UP))
                if p.discount_price is not None and p.discount_price >= p.price:
                    p.discount_price = None  # a discount must stay below the price
                p.save(update_fields=["price", "discount_price", "updated_at"])
                count += 1
    audit(request, "products_bulk", f"{BULK[action]}: {count} product(s)", changes={"products": ("", ", ".join(ids[:50]))})
    messages.success(request, f"{count} product{'' if count == 1 else 's'} updated.")
    nxt = request.POST.get("next", "")
    return redirect(nxt if nxt.startswith("/dashboard/") else "dashboard:products")


# --- CSV import ---

COLUMNS = ["sku", "name", "category", "price", "discount_price", "cost_price", "status", "barcode", "featured",
           "new_arrival", "bestseller", "seo_title", "seo_description", "description", "moq", "stock", "images",
           "brand", "style", "upper_material", "lining", "sole", "closure", "made_in", "options"]
MAX_IMPORT = 5000
MAX_PHOTOS = 8  # per product
MAX_ZIP_MB = 200  # the photos ZIP, unpacked
MAX_ZIP_FILES = 3000


class PhotoArchive:
    """The optional ZIP of product photos. Files are found by name (folders inside the ZIP are ignored) and are
    read, one at a time, only when a row asks for them. Unsafe archives (too big, too many files) are refused."""

    def __init__(self, upload):
        import zipfile
        self.files = {}
        self.error = None
        try:
            self.zip = zipfile.ZipFile(upload)
            members = [m for m in self.zip.infolist() if not m.is_dir()]
        except (zipfile.BadZipFile, OSError):
            self.error = "The photos file is not a valid ZIP file."
            return
        if len(members) > MAX_ZIP_FILES or sum(m.file_size for m in members) > MAX_ZIP_MB * 1024 * 1024:
            self.error = f"The photos ZIP is too big: at most {MAX_ZIP_FILES} files and {MAX_ZIP_MB} MB unpacked."
            return
        for m in members:
            name = m.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if name and not name.startswith((".", "__")):
                self.files.setdefault(name.lower(), m)

    def read(self, name):
        """(ContentFile, problem): the photo, checked to be a real image within the size limit."""
        from django.conf import settings
        from django.core.exceptions import ValidationError
        from django.core.files.base import ContentFile
        from apps.core.fields import validate_image
        member = self.files.get(name.lower())
        if member is None:
            return None, f"photo '{name[:60]}' is not in the ZIP file"
        if member.file_size > settings.MAX_IMAGE_UPLOAD_MB * 1024 * 1024:
            return None, f"photo '{name[:60]}' is larger than {settings.MAX_IMAGE_UPLOAD_MB} MB"
        photo = ContentFile(self.zip.read(member), name=name)
        try:
            validate_image(photo)
        except ValidationError:
            return None, f"photo '{name[:60]}' is not a JPG, PNG or WebP image"
        return photo, None


def find_category(text, categories):
    text = text.strip().lower()
    return categories.get(text) or categories.get(slugify(text))


def decimal_or_none(value, field, errors, required=False):
    value = (value or "").strip().replace(",", "").replace("৳", "")
    if not value:
        if required:
            errors.append(f"{field} is required")
        return None
    try:
        number = Decimal(value)
        if number < 0:
            raise InvalidOperation
        return number.quantize(Decimal("0.01"))
    except InvalidOperation:
        errors.append(f"{field} '{value[:20]}' is not a number")
        return None


def choice(text, choices):
    """The stored value of a choice typed as its name or its code; None when there is no such choice."""
    text = text.strip().lower()
    return next((value for value, label in choices if text in (str(value).lower(), str(label).lower())), None)


def read_options(text, sizes, colors, problems):
    """"Brown/42=5|Brown/43=0|41=3" -> [(size, colour or None, stock)]: one stock figure per size and colour."""
    rows, seen = [], set()
    for part in (x.strip() for x in text.split("|")):
        if not part:
            continue
        option, sep, amount = part.rpartition("=")
        color_name, slash, size_name = option.rpartition("/")
        size = sizes.get(size_name.strip().lower())
        color = colors.get(color_name.strip().lower()) if slash else None
        amount = amount.strip()
        if not sep or not (amount.isascii() and amount.isdecimal() and int(amount) <= 100000):
            problems.append(f"option '{part[:40]}' must look like Brown/42=5 (colour/size=stock)")
        elif size is None:
            problems.append(f"size '{size_name.strip()[:20]}' is not in the Sizes list")
        elif slash and color is None:
            problems.append(f"colour '{color_name.strip()[:30]}' is not in the Colours list")
        elif (size, color) in seen:
            problems.append(f"option '{option[:40]}' is listed twice")
        else:
            seen.add((size, color))
            rows.append((size, color, int(amount)))
    return rows


def yes(value):
    return (value or "").strip().lower() in ("yes", "y", "1", "true", "x")


@staff("catalog.add_product", "catalog.change_product")
def products_import(request):
    report = None
    if request.method == "POST":
        upload = request.FILES.get("file")
        if not upload or upload.size > 5 * 1024 * 1024 or not upload.name.lower().endswith(".csv"):
            messages.error(request, "Choose a CSV file smaller than 5 MB.")
            return redirect("dashboard:products_import")
        archive = None
        if request.FILES.get("photos"):
            zipped = request.FILES["photos"]
            if not zipped.name.lower().endswith(".zip") or zipped.size > MAX_ZIP_MB * 1024 * 1024:
                messages.error(request, f"Choose a ZIP file of photos smaller than {MAX_ZIP_MB} MB.")
                return redirect("dashboard:products_import")
            archive = PhotoArchive(zipped)
            if archive.error:
                messages.error(request, archive.error)
                return redirect("dashboard:products_import")
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            messages.error(request, "Save the file as 'CSV UTF-8' and try again.")
            return redirect("dashboard:products_import")
        report = import_products(text, request.user, dry_run=bool(request.POST.get("check_only")), photos=archive)
        if report["saved"]:
            audit(request, "products_import", f"Imported products: {report['created']} new, {report['updated']} "
                                              f"updated, {report['photos']} photo(s)")
            messages.success(request, f"Saved: {report['created']} new and {report['updated']} updated product(s).")
    return page(request, "dashboard/import.html", "products", "Import products", {
        "report": report, "columns": COLUMNS},
        [("Products", reverse("dashboard:products")), ("Import", None)])


def import_products(text, user, dry_run=False, photos=None):
    """Check every row first; save all of them in one transaction, or none. photos: a PhotoArchive or None."""
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "sku" not in headers or "name" not in headers:
        return {"errors": [(1, "The first row must name the columns, including sku and name.")], "rows": 0,
                "created": 0, "updated": 0, "photos": 0, "notes": [], "saved": False}
    categories = {}
    for c in Category.objects.select_related("parent"):
        categories.setdefault(str(c).lower(), c)
        categories.setdefault(c.slug, c)
        categories.setdefault(c.name.lower(), c)
    brands = {b.name.lower(): b for b in Brand.objects.all()}
    sizes = {s.name.lower(): s for s in Size.objects.all()}
    colors = {c.name.lower(): c for c in Color.objects.all()}
    existing = {p.sku.upper(): p for p in Product.objects.select_related("category__parent")}
    can_cost = user is not None and user.has_perm("dashboard.view_finance")  # others' cost column is ignored
    plan, errors, notes, seen = [], [], [], set()
    for n, raw in enumerate(reader, 2):
        if n - 1 > MAX_IMPORT:
            errors.append((n, f"Too many rows: import at most {MAX_IMPORT} at a time."))
            break
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        problems = []
        sku = row.get("sku", "").upper()[:40]
        if not sku:
            problems.append("sku is required")
        elif sku in seen:
            problems.append("this sku appears twice in the file")
        seen.add(sku)
        product = existing.get(sku)
        values = {}
        if row.get("name") or not product:
            if not row.get("name"):
                problems.append("name is required for a new product")
            values["name"] = row.get("name", "")[:150]
        if row.get("category") or not product:
            category = find_category(row.get("category", ""), categories)
            if category is None:
                problems.append(f"category '{row.get('category', '')[:40]}' was not found")
            values["category"] = category
        if row.get("price") or not product:
            values["price"] = decimal_or_none(row.get("price"), "price", problems, required=True)
        for field in ("discount_price", "cost_price"):
            if field in row and (field != "cost_price" or can_cost):
                values[field] = decimal_or_none(row[field], field, problems)
        if row.get("status"):
            status = row["status"].lower()
            if status not in Product.Status.values:
                problems.append("status must be active, draft or archived")
            values["status"] = status
        for col, field in (("featured", "is_featured"), ("new_arrival", "is_new_arrival"), ("bestseller", "is_bestseller")):
            if col in row:
                values[field] = yes(row[col])
        for field, limit in (("barcode", 40), ("seo_title", 70), ("seo_description", 160), ("description", 5000)):
            if field in row:
                values[field] = row[field][:limit]
        if row.get("moq"):
            if row["moq"].isdigit() and 1 <= int(row["moq"]) <= 100000:
                values["moq"] = int(row["moq"])
            else:
                problems.append("moq must be a whole number from 1 to 100000")
        for col, field, choices in (("upper_material", "upper_material", Product.Material.choices),
                                    ("sole", "sole_material", Product.Sole.choices),
                                    ("closure", "closure", Product.Closure.choices), ("made_in", "made_in", COUNTRIES)):
            if row.get(col):
                values[field] = choice(row[col], choices)
                if values[field] is None:
                    problems.append(f"{col} '{row[col][:30]}' is not one of the choices on the product page")
        for field in ("style", "lining"):
            if row.get(field):
                values[field] = row[field][:60]
        if row.get("brand"):
            values["brand"] = brands.get(row["brand"].lower())
            if values["brand"] is None:
                problems.append(f"brand '{row['brand'][:40]}' is not in the Brands list")
        options = read_options(row.get("options", ""), sizes, colors, problems)
        if options and product is not None:
            notes.append((n, f"{sku}: options are only set for new products; use Manage options on its page"))
            options = []
        category = values.get("category") or (product.category if product else None)
        footwear = bool(category and (category.parent or category).needs_size)
        if footwear and product is None:
            values["unit"] = Product.Unit.PAIR
            if not options and values.get("status", "") == Product.Status.ACTIVE:
                problems.append("footwear needs its sizes and stock in options (Brown/42=5|Brown/43=2) to go on sale")
            elif not options:
                notes.append((n, f"{sku}: saved without sizes; add them before it goes on sale"))
        opening = None
        if row.get("stock"):
            if not (row["stock"].isdigit() and int(row["stock"]) <= 1000000):
                problems.append("stock must be a whole number (0 or more)")
            elif product is not None:
                notes.append((n, f"{sku}: stock is only set for new products; use Inventory > Import to count stock"))
            else:
                opening = int(row["stock"])
        new_photos = []
        names = [x.strip() for x in row.get("images", "").replace(";", "|").split("|") if x.strip()]
        if names:
            had = product.images.count() if product else 0
            if photos is None:
                problems.append("images are named but no ZIP file of photos was uploaded")
            elif had + len(names) > MAX_PHOTOS:
                problems.append(f"at most {MAX_PHOTOS} photos per product ({had} already, {len(names)} in the file)")
            else:
                for name in dict.fromkeys(names):
                    photo, problem = photos.read(name)
                    if problem:
                        problems.append(problem)
                    else:
                        new_photos.append(photo)
        price = values.get("price", product.price if product else None)
        discount = values.get("discount_price", product.discount_price if product else None)
        if price and discount is not None and discount >= price:
            problems.append("discount_price must be lower than price")
        if problems:
            errors.append((n, "; ".join(problems)))
        else:
            plan.append((sku, product, values, opening, new_photos, options, footwear))
    result = {"errors": errors, "notes": notes, "rows": len(plan) + len(errors),
              "created": sum(1 for _, p, *_ in plan if p is None),
              "updated": sum(1 for _, p, *_ in plan if p is not None),
              "photos": sum(len(x[4]) for x in plan), "saved": False, "dry_run": dry_run}
    if errors or dry_run:
        return result
    try:
        with transaction.atomic():
            for sku, product, values, opening, new_photos, options, footwear in plan:
                if product is None:
                    product = Product(sku=sku)
                for field, value in values.items():
                    setattr(product, field, value)
                product.full_clean(exclude=["slug"])
                product.save()
                for size, color, amount in options:
                    variant = ProductVariant.objects.create(product=product, size=size, color=color)
                    if amount:
                        stock.adjust(variant, amount, stock.R.OPENING, user=user, note="Product import")
                if not footwear and not product.variants.exists():
                    variant = ProductVariant.objects.create(product=product)  # one option, so it can be sold
                    if opening:
                        stock.adjust(variant, opening, stock.R.OPENING, user=user, note="Product import")
                last = product.images.aggregate(m=Max("order"))["m"] if new_photos else None
                start = 0 if last is None else last + 1
                for i, photo in enumerate(new_photos):  # in file order; the first is the main photo
                    ProductImage.objects.create(product=product, image=photo, order=start + i,
                                                alt_text=product.name[:150])
    except (IntegrityError, Exception) as exc:  # nothing is saved if any row fails here
        from django.core.exceptions import ValidationError
        message = "; ".join(sum(exc.message_dict.values(), [])) if isinstance(exc, ValidationError) else str(exc)
        result["errors"] = [(0, f"Nothing was saved: {sku}: {message[:200]}")]
        return result
    result["saved"] = True
    return result


@staff("catalog.view_product")
def import_template(request):
    from django.http import HttpResponse
    example = ("SHOE-001,Example sandal,Men / Open-Toe Sandals,2450,,,draft,,no,yes,no,,,"
               "\"Replace this row with your own product, price and stock.\",1,,front.jpg|side.jpg|sole.jpg,"
               ",Two-strap sandal,Genuine leather,,Rubber,Buckle,China,Brown/41=0|Brown/42=0|Black/42=0")
    response = HttpResponse("﻿" + ",".join(COLUMNS) + "\n" + example + "\n", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="products-template.csv"'
    return response


def product_search_choices(term, limit=20):
    """Options for stock forms: 'SKU - name (option)'."""
    found = ProductVariant.objects.select_related("product", "size", "color", "inventory").filter(
        Q(product__name__icontains=term) | Q(product__sku__icontains=term) | Q(barcode=term))[:limit]
    return found
