import csv
import io
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import product as combinations

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q, Sum
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, Inventory, Product, ProductImage, ProductVariant
from apps.stock import services as stock

from ..access import staff
from ..audit import audit, diff, snapshot
from ..barcode import code128_svg
from ..common import page
from ..exports import respond
from ..filters import get, paginate, product_filter, sorted_by
from ..forms import ProductForm

SORTS = {"name": "name", "price": "price", "created": "created_at", "stock": "units", "sku": "sku"}
AUDITED = ["name", "sku", "barcode", "category", "price", "discount_price", "cost_price", "status",
           "is_featured", "is_new_arrival", "is_bestseller", "seo_title", "seo_description"]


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
    return page(request, "dashboard/products.html", "products", "Products", {
        "page": paginate(found, request.GET), "sort": sort, "statuses": Product.Status.choices,
        "categories": category_choices(), "params": request.GET,
        "show_costs": request.user.has_perm("dashboard.view_finance"),
        "can_export": request.user.has_perm("dashboard.export_data")}, [("Products", None)])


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
    """Make the product's options match the ticked sizes and colours."""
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


def product_edit(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    before = snapshot(product, AUDITED) if product else {}
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    show_costs = request.user.has_perm("dashboard.view_finance")
    if not show_costs:
        del form.fields["cost_price"]  # never sent to people without finance access, and never changed by them
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            product = form.save()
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
            audit(request, "product_edit" if pk else "product_add",
                  f"{'Edited' if pk else 'Added'} product {product.name}", product, changes)
        messages.success(request, f"{product.name} was saved.")
        return redirect("dashboard:product", product.pk)
    inventories = Inventory.objects.filter(variant__product=product).select_related(
        "variant__size", "variant__color", "variant__product") if product else []
    title = product.name if product else "Add product"
    return page(request, "dashboard/product_form.html", "products", title, {
        "form": form, "product": product, "inventories": inventories, "show_costs": show_costs,
        "barcode": code128_svg(product.barcode or product.sku, height=44) if product else ""},
        [("Products", reverse("dashboard:products")), (title, None)])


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
            ProductVariant.objects.create(product=copy, size_id=v.size_id, color_id=v.color_id)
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
           "new_arrival", "bestseller", "seo_title", "seo_description", "description"]
MAX_IMPORT = 5000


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
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            messages.error(request, "Save the file as 'CSV UTF-8' and try again.")
            return redirect("dashboard:products_import")
        report = import_products(text, request.user, dry_run=bool(request.POST.get("check_only")))
        if report["saved"]:
            audit(request, "products_import", f"Imported products: {report['created']} new, {report['updated']} updated")
            messages.success(request, f"Saved: {report['created']} new and {report['updated']} updated product(s).")
    return page(request, "dashboard/import.html", "products", "Import products", {
        "report": report, "columns": COLUMNS},
        [("Products", reverse("dashboard:products")), ("Import", None)])


def import_products(text, user, dry_run=False):
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "sku" not in headers or "name" not in headers:
        return {"errors": [(1, "The first row must name the columns, including sku and name.")], "rows": 0,
                "created": 0, "updated": 0, "saved": False}
    categories = {}
    for c in Category.objects.select_related("parent"):
        categories.setdefault(str(c).lower(), c)
        categories.setdefault(c.slug, c)
        categories.setdefault(c.name.lower(), c)
    existing = {p.sku.upper(): p for p in Product.objects.all()}
    can_cost = user is not None and user.has_perm("dashboard.view_finance")  # others' cost column is ignored
    plan, errors, seen = [], [], set()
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
        price = values.get("price", product.price if product else None)
        discount = values.get("discount_price", product.discount_price if product else None)
        if price and discount is not None and discount >= price:
            problems.append("discount_price must be lower than price")
        if problems:
            errors.append((n, "; ".join(problems)))
        else:
            plan.append((sku, product, values))
    result = {"errors": errors, "rows": len(plan) + len(errors), "created": sum(1 for _, p, _ in plan if p is None),
              "updated": sum(1 for _, p, _ in plan if p is not None), "saved": False, "dry_run": dry_run}
    if errors or dry_run:
        return result
    try:
        with transaction.atomic():
            for sku, product, values in plan:
                if product is None:
                    product = Product(sku=sku)
                for field, value in values.items():
                    setattr(product, field, value)
                product.full_clean(exclude=["slug"])
                product.save()
                if not product.variants.exists():
                    ProductVariant.objects.create(product=product)  # one option, so it can be stocked and sold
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
    response = HttpResponse("﻿" + ",".join(COLUMNS) + "\nSHIRT-001,Cotton shirt,Men's Fashion / Polos,1290,,650,"
                            "active,,no,yes,no,,,A breathable cotton shirt.\n", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="products-template.csv"'
    return response


def product_search_choices(term, limit=20):
    """Options for stock forms: 'SKU - name (option)'."""
    found = ProductVariant.objects.select_related("product", "size", "color", "inventory").filter(
        Q(product__name__icontains=term) | Q(product__sku__icontains=term) | Q(barcode=term))[:limit]
    return found
