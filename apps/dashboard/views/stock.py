import csv
import io
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from apps.catalog.models import Inventory, ProductVariant
from apps.stock import services as stock
from apps.stock.models import (DamageRecord, PurchaseOrder, PurchaseOrderItem, StockMovement, Supplier, Warehouse,
                               warehouse_balances)
from apps.stock.services import StockError

from ..access import staff
from ..audit import audit
from ..common import badge, dates, link, money, page, records, search, select
from ..exports import respond
from ..filters import date_range, get, paginate, sorted_by


def variant_label(v):
    return f"{v.sku} · {v.product.name}" + (f" ({v.label})" if v.label else "")


@staff("catalog.view_inventory")
def inventory(request):
    term, level = get(request.GET, "q"), get(request.GET, "level")
    found = Inventory.objects.select_related("variant__product", "variant__size", "variant__color")
    if term:
        found = found.filter(Q(variant__product__name__icontains=term) | Q(variant__product__sku__icontains=term)
                             | Q(variant__barcode=term) | Q(variant__product__barcode=term))
    if level == "low" or get(request.GET, "low"):
        found = found.filter(quantity__gt=0, quantity__lte=F("low_stock_level"))
    elif level == "out":
        found = found.filter(quantity=0)
    found, sort = sorted_by(found, request.GET, {"product": "variant__product__name", "stock": "quantity"},
                            ["variant__product__name", "id"])
    if fmt := get(request.GET, "export"):
        if not request.user.has_perm("dashboard.export_data"):
            raise PermissionDenied
        return respond(request, "dataset", "stock", {"low": level == "low"}, fmt) or redirect("dashboard:downloads")
    page_obj = paginate(found, request.GET, 50)
    warehouses = list(Warehouse.objects.filter(is_active=True))
    balances = warehouse_balances([i.variant_id for i in page_obj]) if len(warehouses) > 1 else {}
    for i in page_obj:
        i.by_warehouse = [balances.get((i.variant_id, w.pk), 0) for w in warehouses] if balances else []
    if request.method == "POST":
        if not request.user.has_perm("catalog.change_inventory"):
            raise PermissionDenied
        changed = 0
        with transaction.atomic():
            ids = [k[4:] for k in request.POST if k.startswith("old-") and k[4:].isdecimal()][:100]
            for inv in Inventory.objects.filter(pk__in=ids).select_related("variant"):
                old, new = request.POST.get(f"old-{inv.pk}", ""), request.POST.get(f"stock-{inv.pk}", "")
                low = request.POST.get(f"low-{inv.pk}", "")
                if old.isdecimal() and new.isdecimal() and old != new and len(new) < 7:
                    stock.change_total(inv.variant, int(new) - int(old), request.user, note="Edited on the stock page")
                    changed += 1
                if low.isdecimal() and len(low) < 6 and int(low) != inv.low_stock_level:
                    Inventory.objects.filter(pk=inv.pk).update(low_stock_level=int(low))
        if changed:
            audit(request, "stock_edit", f"Edited stock of {changed} option(s)")
        messages.success(request, "Stock updated.")
        return redirect(request.get_full_path())
    return page(request, "dashboard/inventory.html", "inventory", "Stock levels", {
        "page": page_obj, "term": term, "level": level, "sort": sort, "warehouses": warehouses if balances else [],
        "valuation": stock.valuation() if request.user.has_perm("dashboard.view_finance") else None,
        "can_export": request.user.has_perm("dashboard.export_data"),
        "can_edit": request.user.has_perm("catalog.change_inventory")}, [("Stock levels", None)])


class VariantField(forms.CharField):
    """Type a SKU or barcode (the page suggests matches)."""

    def clean(self, value):
        value = super().clean(value).strip()
        return find_variant(value.split(" · ")[0].strip())


def find_variant(code):
    """An option by its full SKU (product SKU + colour + size), its barcode, or a one-option product's code."""
    from django.db.models.functions import Upper
    code = code.upper()
    parts = code.split("-")
    prefixes = ["-".join(parts[:i]) for i in range(1, len(parts) + 1)]
    candidates = ProductVariant.objects.select_related("product", "size", "color").annotate(
        product_sku=Upper("product__sku")).filter(Q(product_sku__in=prefixes) | Q(barcode__iexact=code)
                                                  | Q(product__barcode__iexact=code))[:300]
    for v in candidates:
        if v.sku.upper() == code or v.barcode.upper() == code:
            return v
    singles = [v for v in candidates if v.product.barcode.upper() == code or v.product.sku.upper() == code]
    if len(singles) == 1:
        return singles[0]
    raise forms.ValidationError("No product option has that SKU or barcode. Pick one from the suggestions.")


class AdjustForm(forms.Form):
    REASONS = [(r.value, r.label) for r in (StockMovement.Reason.COUNT, StockMovement.Reason.FOUND,
                                             StockMovement.Reason.LOST, StockMovement.Reason.DAMAGED)]
    variant = VariantField(label="Product option (SKU or barcode)", widget=forms.TextInput(attrs={
        "list": "variant-list", "data-variant-search": "/dashboard/inventory/options/", "autocomplete": "off"}))
    warehouse = forms.ModelChoiceField(Warehouse.objects.filter(is_active=True), empty_label=None)
    reason = forms.ChoiceField(choices=REASONS)
    quantity = forms.IntegerField(min_value=0, max_value=100000, help_text=(
        "For a count: the number you counted in this warehouse. Otherwise: how many items were found, lost or damaged."))
    note = forms.CharField(max_length=200, required=False)


@staff("stock.add_stockmovement", "catalog.change_inventory")
def stock_adjust(request):
    form = AdjustForm(request.POST or None, initial={"warehouse": stock.default_warehouse()})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        R = StockMovement.Reason
        try:
            if d["reason"] == R.COUNT:
                movement = stock.count(d["variant"], d["warehouse"], d["quantity"], request.user, d["note"])
            elif d["quantity"] == 0:
                raise StockError("Enter how many items.")
            elif d["reason"] == R.FOUND:
                movement = stock.adjust(d["variant"], d["quantity"], R.FOUND, warehouse=d["warehouse"],
                                        user=request.user, note=d["note"])
            elif d["reason"] == R.DAMAGED:
                stock.record_damage(d["variant"], d["quantity"], d["warehouse"], DamageRecord.Source.STOCK,
                                    request.user, d["note"])
                movement = True
            else:
                movement = stock.adjust(d["variant"], -d["quantity"], R.LOST, warehouse=d["warehouse"],
                                        user=request.user, note=d["note"])
            audit(request, "stock_adjust", f"{dict(AdjustForm.REASONS)[d['reason']]}: {d['variant']} "
                                           f"({d['quantity']}) at {d['warehouse']}", d["variant"].product)
            messages.success(request, "Stock saved." if movement else "The count matched; nothing changed.")
            return redirect("dashboard:stock_adjust")
        except StockError as exc:
            form.add_error(None, str(exc))
    return page(request, "dashboard/form.html", "inventory", "Stock adjustment", {
        "form": form, "submit": "Save", "variant_list": True, "cancel": reverse("dashboard:inventory"),
        "intro": "Record a stock count, items found, lost or damaged. Every change is kept in the stock history."},
        [("Stock levels", reverse("dashboard:inventory")), ("Adjustment", None)])


class TransferForm(forms.Form):
    variant = AdjustForm.base_fields["variant"]
    source = forms.ModelChoiceField(Warehouse.objects.filter(is_active=True), label="From", empty_label=None)
    target = forms.ModelChoiceField(Warehouse.objects.filter(is_active=True), label="To", empty_label=None)
    quantity = forms.IntegerField(min_value=1, max_value=100000)
    note = forms.CharField(max_length=200, required=False)


@staff("stock.add_stockmovement")
def stock_transfer(request):
    form = TransferForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            stock.transfer(d["variant"], d["quantity"], d["source"], d["target"], request.user, d["note"])
            audit(request, "stock_transfer", f"Moved {d['quantity']} x {d['variant']} from {d['source']} to {d['target']}",
                  d["variant"].product)
            messages.success(request, "Stock moved.")
            return redirect("dashboard:stock_transfer")
        except StockError as exc:
            form.add_error(None, str(exc))
    return page(request, "dashboard/form.html", "inventory", "Move stock between warehouses", {
        "form": form, "submit": "Move stock", "variant_list": True, "cancel": reverse("dashboard:inventory")},
        [("Stock levels", reverse("dashboard:inventory")), ("Move stock", None)])


@staff("catalog.view_inventory")
def variant_options(request):
    """Suggestions for the SKU box (debounced in the browser)."""
    from django.http import JsonResponse
    term = get(request.GET, "q")
    found = []
    if len(term) >= 2:
        found = [variant_label(v) for v in ProductVariant.objects.select_related("product", "size", "color").filter(
            Q(product__name__icontains=term) | Q(product__sku__icontains=term) | Q(barcode=term))[:15]]
    return JsonResponse({"options": found})


@staff("stock.view_stockmovement")
def movements(request):
    found = StockMovement.objects.select_related("variant__product", "variant__size", "variant__color", "warehouse",
                                                 "created_by", "order", "purchase_order")
    term, reason, wh = get(request.GET, "q"), get(request.GET, "reason"), get(request.GET, "warehouse")
    if term:
        found = found.filter(Q(variant__product__name__icontains=term) | Q(variant__product__sku__icontains=term)
                             | Q(note__icontains=term))
    if reason in StockMovement.Reason.values:
        found = found.filter(reason=reason)
    if wh.isdecimal():
        found = found.filter(warehouse_id=wh)
    found = date_range(found, request.GET)
    return records(
        request, active="movements", title="Stock history", queryset=found,
        columns=[("When", None, ""), ("Product option", None, ""), ("Warehouse", None, ""), ("Change", None, "r"),
                 ("Total after", None, "r"), ("Reason", None, ""), ("Reference", None, ""), ("By", None, "")],
        row=lambda m: [m.created_at, variant_label(m.variant), m.warehouse.name,
                       {"delta": m.change}, m.balance_after, m.get_reason_display(),
                       link(m.order.number, reverse("dashboard:order", args=[m.order_id])) if m.order_id else
                       link(m.purchase_order.number, reverse("dashboard:purchase", args=[m.purchase_order_id]))
                       if m.purchase_order_id else m.note or "-", m.created_by.email if m.created_by else "system"],
        filters=[search(term, "Product, SKU or note"), select("reason", "Reason", StockMovement.Reason.choices, reason),
                 select("warehouse", "Warehouse", [(str(w.pk), w.name) for w in Warehouse.objects.all()], wh),
                 *dates(request.GET)],
        actions=[a for a in [
            {"label": "Adjust stock", "url": reverse("dashboard:stock_adjust"), "icon": "plus"}
            if request.user.has_perm("stock.add_stockmovement") else None,
            {"label": "Move between warehouses", "url": reverse("dashboard:stock_transfer"), "icon": "arrow-left-right",
             "style": "outline"} if request.user.has_perm("stock.add_stockmovement") else None] if a],
        crumbs=[("Stock levels", reverse("dashboard:inventory")), ("History", None)], size=50)


@staff("stock.view_damagerecord")
def damages(request):
    found = date_range(DamageRecord.objects.select_related("variant__product", "variant__size", "variant__color",
                                                           "warehouse", "order", "created_by"), request.GET)
    source = get(request.GET, "source")
    if source in DamageRecord.Source.values:
        found = found.filter(source=source)
    return records(
        request, active="damages", title="Damaged goods",
        empty="No damaged stock recorded.", queryset=found,
        columns=[("When", None, ""), ("Product option", None, ""), ("Qty", None, "r"), ("Source", None, ""),
                 ("Warehouse", None, ""), ("Value at cost", None, "r"), ("Note", None, "")],
        row=lambda d: [d.created_at, variant_label(d.variant), d.quantity, d.get_source_display(), d.warehouse.name,
                       money(d.value) if request.user.has_perm("dashboard.view_finance") else "-",
                       link(d.order.number, reverse("dashboard:order", args=[d.order_id])) if d.order_id else d.note or "-"],
        filters=[select("source", "Source", DamageRecord.Source.choices, source), *dates(request.GET)],
        actions=[{"label": "Record damage", "url": reverse("dashboard:stock_adjust"), "icon": "plus"}]
        if request.user.has_perm("stock.add_stockmovement") else [],
        intro="Damaged stock is taken out of the sellable stock. Damaged returns never go back into it.")


# --- Purchase orders ---

@staff("stock.view_purchaseorder")
def purchases(request):
    found = PurchaseOrder.objects.select_related("supplier", "warehouse").prefetch_related("items")
    status, supplier = get(request.GET, "status"), get(request.GET, "supplier")
    if status in PurchaseOrder.Status.values:
        found = found.filter(status=status)
    if supplier.isdecimal():
        found = found.filter(supplier_id=supplier)
    return records(
        request, active="purchases", title="Purchase orders",
        empty="No purchase orders yet.", queryset=found,
        columns=[("Number", None, ""), ("Supplier", None, ""), ("Warehouse", None, ""), ("Status", None, ""),
                 ("Expected", None, ""), ("Total", None, "r")],
        row=lambda p: [link(p.number, reverse("dashboard:purchase", args=[p.pk])), p.supplier.name, p.warehouse.name,
                       badge(p.status, p.get_status_display()), p.expected_on or "-", money(p.total)],
        filters=[select("status", "Status", PurchaseOrder.Status.choices, status),
                 select("supplier", "Supplier", [(str(s.pk), s.name) for s in Supplier.objects.all()], supplier)],
        actions=[{"label": "New purchase order", "url": reverse("dashboard:purchase_new"), "icon": "plus"}]
        if request.user.has_perm("stock.add_purchaseorder") else [])


class PurchaseForm(forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "warehouse", "expected_on", "note"]
        widgets = {"expected_on": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True)
        self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True)


@staff("stock.add_purchaseorder")
def purchase_new(request):
    form = PurchaseForm(request.POST or None, initial={"warehouse": stock.default_warehouse()})
    if not Supplier.objects.exists():
        messages.info(request, "Add a supplier first.")
        return redirect("dashboard:crud_new", "suppliers")
    if request.method == "POST" and form.is_valid():
        po = form.save(commit=False)
        po.created_by = request.user
        po.save()
        audit(request, "purchase_add", f"Created purchase order {po.number}", po)
        return redirect("dashboard:purchase", po.pk)
    return page(request, "dashboard/form.html", "purchases", "New purchase order", {
        "form": form, "submit": "Create and add products", "cancel": reverse("dashboard:purchases")},
        [("Purchase orders", reverse("dashboard:purchases")), ("New", None)])


@staff("stock.view_purchaseorder")
def purchase(request, pk):
    po = get_object_or_404(PurchaseOrder.objects.select_related("supplier", "warehouse", "created_by"), pk=pk)
    items = list(po.items.select_related("variant__product", "variant__size", "variant__color"))
    if request.method == "POST":
        if not request.user.has_perm("stock.change_purchaseorder"):
            raise PermissionDenied
        action = request.POST.get("action")
        try:
            purchase_action(request, po, action, items)
        except StockError as exc:
            messages.error(request, str(exc))
        return redirect("dashboard:purchase", pk)
    return page(request, "dashboard/purchase.html", "purchases", po.number, {
        "po": po, "items": items, "can_change": request.user.has_perm("stock.change_purchaseorder"),
        "can_receive": request.user.has_perm("stock.add_stockmovement")},
        [("Purchase orders", reverse("dashboard:purchases")), (po.number, None)])


def purchase_action(request, po, action, items):
    S = PurchaseOrder.Status
    if action == "add" and po.status == S.DRAFT:
        try:
            variant = VariantField().clean(request.POST.get("variant", ""))
        except forms.ValidationError as exc:
            raise StockError(exc.messages[0])
        qty, cost = request.POST.get("quantity", ""), request.POST.get("unit_cost", "")
        try:
            cost = Decimal(cost)
            if not qty.isdecimal() or int(qty) < 1 or cost < 0:
                raise InvalidOperation
        except (InvalidOperation, forms.ValidationError):
            raise StockError("Enter a quantity and the cost of one piece.")
        PurchaseOrderItem.objects.update_or_create(purchase_order=po, variant=variant,
                                                   defaults={"quantity": int(qty), "unit_cost": cost})
        messages.success(request, "Line added.")
    elif action == "remove" and po.status == S.DRAFT:
        PurchaseOrderItem.objects.filter(purchase_order=po, pk=request.POST.get("item", "0")).delete()
    elif action == "order" and po.status == S.DRAFT:
        if not items:
            raise StockError("Add at least one product.")
        po.status = S.ORDERED
        po.save(update_fields=["status", "updated_at"])
        audit(request, "purchase_order", f"Marked {po.number} as ordered", po)
        messages.success(request, "Marked as ordered. Receive the goods here when they arrive.")
    elif action == "receive":
        if not request.user.has_perm("stock.add_stockmovement"):
            raise PermissionDenied
        quantities = {}
        for item in items:
            value = request.POST.get(f"receive-{item.pk}", "0") or "0"
            if not value.isdecimal():
                raise StockError("Enter whole numbers.")
            quantities[item.pk] = int(value)
        received = stock.receive_purchase(po, quantities, request.user)
        audit(request, "purchase_receive", f"Received {received} item(s) on {po.number}", po)
        messages.success(request, f"{received} item(s) added to {po.warehouse}.")
    elif action == "cancel" and po.status in (S.DRAFT, S.ORDERED):
        po.status = S.CANCELLED
        po.save(update_fields=["status", "updated_at"])
        audit(request, "purchase_cancel", f"Cancelled {po.number}", po)
        messages.success(request, "Purchase order cancelled.")
    else:
        raise StockError("That is not possible for this purchase order now.")


@staff("stock.add_stockmovement", "catalog.change_inventory")
def stock_import(request):
    """A stock count from a spreadsheet: columns sku, quantity (and optionally warehouse code)."""
    report = None
    if request.method == "POST":
        upload = request.FILES.get("file")
        if not upload or upload.size > 5 * 1024 * 1024:
            messages.error(request, "Choose a CSV file smaller than 5 MB.")
            return redirect("dashboard:stock_import")
        try:
            rows = list(csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig"))))
        except (UnicodeDecodeError, csv.Error):
            messages.error(request, "Save the file as 'CSV UTF-8' and try again.")
            return redirect("dashboard:stock_import")
        report = import_counts(rows[:10000], request.user, bool(request.POST.get("check_only")))
        if report["saved"]:
            audit(request, "stock_import", f"Imported a stock count: {report['changed']} option(s) changed")
            messages.success(request, f"Stock count saved: {report['changed']} option(s) changed.")
    return page(request, "dashboard/import.html", "inventory", "Import a stock count", {
        "report": report, "columns": ["sku", "quantity", "warehouse"], "stock": True},
        [("Stock levels", reverse("dashboard:inventory")), ("Import a count", None)])


def import_counts(rows, user, dry_run):
    variants = {v.sku.upper(): v for v in ProductVariant.objects.select_related("product", "size", "color")}
    warehouses = {w.code.upper(): w for w in Warehouse.objects.all()}
    default = stock.default_warehouse()
    plan, errors = [], []
    for n, raw in enumerate(rows, 2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        variant = variants.get(row.get("sku", "").upper())
        warehouse = warehouses.get(row.get("warehouse", "").upper()) if row.get("warehouse") else default
        qty = row.get("quantity", "")
        problems = [p for p, bad in (("unknown sku (use the option SKU from the stock export)", variant is None),
                                     ("unknown warehouse code", warehouse is None),
                                     ("quantity must be a whole number", not qty.isdecimal())) if bad]
        if problems:
            errors.append((n, "; ".join(problems)))
        else:
            plan.append((variant, warehouse, int(qty)))
    report = {"errors": errors, "rows": len(rows), "created": 0, "updated": len(plan), "saved": False,
              "dry_run": dry_run, "changed": 0}
    if errors or dry_run:
        return report
    with transaction.atomic():
        report["changed"] = sum(1 for v, w, q in plan if stock.count(v, w, q, user, "Stock count import"))
    report["saved"] = True
    return report
