"""Every stock change goes through these functions, inside a transaction, so the ledger always matches
Inventory.quantity and two people (or a sale and a stock count) cannot overwrite each other."""
from django.db import transaction
from django.db.models import F, Sum

from apps.catalog.models import Inventory

from .models import DamageRecord, PurchaseOrder, StockMovement, Warehouse, warehouse_balances

R = StockMovement.Reason


class StockError(Exception):
    """A stock change that cannot be made; the message can be shown to staff."""


def default_warehouse():
    warehouse = Warehouse.objects.filter(is_default=True).first() or Warehouse.objects.order_by("id").first()
    if warehouse is None:
        warehouse = Warehouse.objects.create(name="Main warehouse", code="MAIN", is_default=True)
    return warehouse


def balance(variant, warehouse):
    return StockMovement.objects.filter(variant=variant, warehouse=warehouse).aggregate(t=Sum("change"))["t"] or 0


def _locked_inventory(variant):
    Inventory.objects.get_or_create(variant=variant)
    return Inventory.objects.select_for_update().get(variant=variant)


@transaction.atomic
def adjust(variant, change, reason, *, warehouse=None, user=None, note="", order=None, purchase_order=None):
    """Add (positive) or remove (negative) stock in one warehouse. Returns the movement."""
    if not change:
        raise StockError("The change cannot be zero.")
    warehouse = warehouse or default_warehouse()
    inventory = _locked_inventory(variant)  # every change to this variant waits here
    if change < 0:
        if inventory.quantity + change < 0:
            raise StockError(f"{variant}: only {inventory.quantity} in stock in total.")
        here = balance(variant, warehouse)
        if here + change < 0:
            raise StockError(f"{variant}: only {here} in {warehouse}.")
    inventory.quantity += change
    inventory.save(update_fields=["quantity", "updated_at"])
    return StockMovement.objects.create(
        variant=variant, warehouse=warehouse, change=change, balance_after=inventory.quantity, reason=reason,
        note=note[:200], order=order, purchase_order=purchase_order, created_by=_user(user))


def _user(user):
    return user if user is not None and getattr(user, "is_authenticated", False) else None


@transaction.atomic
def count(variant, warehouse, counted, user=None, note=""):
    """Record a physical count: the warehouse's stock becomes `counted`."""
    if counted < 0:
        raise StockError("A count cannot be negative.")
    _locked_inventory(variant)
    difference = counted - balance(variant, warehouse)
    if difference:
        return adjust(variant, difference, R.COUNT, warehouse=warehouse, user=user, note=note or "Stock count")
    return None


@transaction.atomic
def set_total(variant, quantity, user=None, note="Stock edited"):
    """Set the total buyable stock (used by the simple product form). The difference goes to the main warehouse,
    or for a reduction is taken from warehouses in order."""
    inventory = _locked_inventory(variant)
    difference = quantity - inventory.quantity
    if difference > 0:
        adjust(variant, difference, R.COUNT, user=user, note=note)
    elif difference < 0:
        _take(variant, -difference, R.COUNT, user=user, note=note)


@transaction.atomic
def transfer(variant, quantity, source, target, user=None, note=""):
    if source == target:
        raise StockError("Choose two different warehouses.")
    if quantity < 1:
        raise StockError("Move at least one item.")
    _locked_inventory(variant)
    if balance(variant, source) < quantity:
        raise StockError(f"{variant}: only {balance(variant, source)} in {source}.")
    adjust(variant, -quantity, R.TRANSFER_OUT, warehouse=source, user=user, note=note or f"To {target}")
    adjust(variant, quantity, R.TRANSFER_IN, warehouse=target, user=user, note=note or f"From {source}")


@transaction.atomic
def record_damage(variant, quantity, warehouse, source, user=None, note="", order=None):
    """Damaged goods found in stock leave the stock; damaged returns never re-enter it."""
    from apps.catalog.models import ProductVariant
    cost = ProductVariant.objects.select_related("product").get(pk=variant.pk).product.cost_price
    if source == DamageRecord.Source.STOCK:
        adjust(variant, -quantity, R.DAMAGED, warehouse=warehouse, user=user, note=note or "Damaged", order=order)
    return DamageRecord.objects.create(variant=variant, warehouse=warehouse, quantity=quantity, source=source,
                                       unit_cost=cost, order=order, note=note[:250], created_by=_user(user))


def _take(variant, quantity, reason, user=None, note="", order=None):
    """Remove stock, main warehouse first, then the others by priority. Inventory must be locked by the caller."""
    found = warehouse_balances([variant.pk])
    remaining = quantity
    for warehouse in Warehouse.objects.filter(is_active=True):
        here = found.get((variant.pk, warehouse.pk), 0)
        if remaining and here > 0:
            step = min(here, remaining)
            adjust(variant, -step, reason, warehouse=warehouse, user=user, note=note, order=order)
            remaining -= step
    if remaining:  # the ledger was out of step (for example stock edited outside the dashboard)
        reconcile_variant(variant)
        adjust(variant, -remaining, reason, warehouse=default_warehouse(), user=user, note=note, order=order)


def reserve_for_order(order, items):
    """Take stock for a new order. Returns the first item that is no longer available, or None.

    The conditional UPDATE locks the stock row, so two checkouts can never sell the same last item.
    """
    for item in sorted(items, key=lambda i: i.variant_id):
        if not Inventory.objects.filter(variant_id=item.variant_id, quantity__gte=item.quantity).exists():
            return item
        inventory = _locked_inventory(item.variant)
        if inventory.quantity < item.quantity:
            return item
        _take(item.variant, item.quantity, R.SALE, note=order.number, order=order)
    return None


@transaction.atomic
def release_order(order, user=None):
    """Put a cancelled order's items back where they were taken from."""
    taken = list(StockMovement.objects.filter(order=order, reason=R.SALE).values("variant_id", "warehouse_id").annotate(
        qty=Sum("change")).order_by("variant_id"))
    if taken:
        for row in taken:
            if row["qty"] < 0:
                adjust(_variant(row["variant_id"]), -row["qty"], R.CANCEL, warehouse=Warehouse.objects.get(
                    pk=row["warehouse_id"]), user=user, note=order.number, order=order)
        return
    for item in order.items.exclude(variant=None).order_by("variant_id"):  # orders placed before the ledger
        adjust(item.variant, item.quantity, R.CANCEL, user=user, note=order.number, order=order)


def _variant(pk):
    from apps.catalog.models import ProductVariant
    return ProductVariant.objects.get(pk=pk)


@transaction.atomic
def receive_return(order, quantities, warehouse, user=None):
    """quantities: {order item id: (back in stock, damaged)}. Returns how many items were received."""
    from apps.orders.models import OrderItem
    received = 0
    for item in OrderItem.objects.select_for_update().filter(order=order).exclude(variant=None):
        good, damaged = quantities.get(item.pk, (0, 0))
        if not good and not damaged:
            continue
        if good < 0 or damaged < 0 or item.returned_quantity + good + damaged > item.quantity:
            raise StockError(f"{item.name}: more items than were sold and not yet returned.")
        if good:
            adjust(item.variant, good, R.RETURN, warehouse=warehouse, user=user, note=order.number, order=order)
        if damaged:
            record_damage(item.variant, damaged, warehouse, DamageRecord.Source.RETURN, user, order.number, order)
        item.returned_quantity += good + damaged
        item.save(update_fields=["returned_quantity"])
        received += good + damaged
    if not received:
        raise StockError("Enter how many items came back.")
    return received


@transaction.atomic
def receive_purchase(purchase_order, quantities, user=None):
    """quantities: {purchase order item id: number received now}."""
    po = PurchaseOrder.objects.select_for_update().get(pk=purchase_order.pk)
    if not po.can_receive:
        raise StockError("Only an ordered purchase can be received.")
    received = 0
    for item in po.items.select_related("variant__product"):
        qty = quantities.get(item.pk, 0)
        if not qty:
            continue
        if qty < 0 or qty > item.outstanding:
            raise StockError(f"{item.variant}: at most {item.outstanding} still to receive.")
        adjust(item.variant, qty, R.PURCHASE, warehouse=po.warehouse, user=user, note=po.number, purchase_order=po)
        item.received_quantity += qty
        item.save(update_fields=["received_quantity"])
        received += qty
        product = item.variant.product
        if product.cost_price != item.unit_cost:  # newest purchase price becomes the cost price
            type(product).objects.filter(pk=product.pk).update(cost_price=item.unit_cost)
    if not received:
        raise StockError("Enter how many items arrived.")
    po.status = (PurchaseOrder.Status.RECEIVED if all(i.outstanding == 0 for i in po.items.all())
                 else PurchaseOrder.Status.PARTIAL)
    po.save(update_fields=["status", "updated_at"])
    return received


def reconcile_variant(variant):
    total = StockMovement.objects.filter(variant=variant).aggregate(t=Sum("change"))["t"] or 0
    quantity = Inventory.objects.filter(variant=variant).values_list("quantity", flat=True).first() or 0
    if total != quantity:
        StockMovement.objects.create(variant=variant, warehouse=default_warehouse(), change=quantity - total,
                                     balance_after=quantity, reason=R.RECONCILE,
                                     note="Stock was changed outside the dashboard")


def reconcile_all():
    """Bring the ledger in line with Inventory after imports or edits made outside these functions.
    Returns the number of variants corrected."""
    ledger = dict(StockMovement.objects.values("variant_id").annotate(t=Sum("change")).values_list("variant_id", "t")
                  .order_by())
    warehouse = default_warehouse()
    fixes = [StockMovement(variant_id=variant_id, warehouse=warehouse, change=quantity - ledger.get(variant_id, 0),
                           balance_after=quantity, reason=R.OPENING if variant_id not in ledger else R.RECONCILE,
                           note="Opening balance" if variant_id not in ledger else "Stock was changed outside the dashboard")
             for variant_id, quantity in Inventory.objects.values_list("variant_id", "quantity")
             if quantity != ledger.get(variant_id, 0)]
    StockMovement.objects.bulk_create(fixes, batch_size=500)
    return len(fixes)


def valuation():
    """Stock value at cost price, and how many items have no cost price yet."""
    from django.db.models import DecimalField, ExpressionWrapper, Q
    rows = Inventory.objects.filter(quantity__gt=0).aggregate(
        value=Sum(ExpressionWrapper(F("quantity") * F("variant__product__cost_price"),
                                    output_field=DecimalField(max_digits=16, decimal_places=2))),
        retail=Sum(ExpressionWrapper(F("quantity") * F("variant__product__price"),
                                     output_field=DecimalField(max_digits=16, decimal_places=2))),
        units=Sum("quantity"),
        uncosted=Sum("quantity", filter=Q(variant__product__cost_price__isnull=True)))
    return {k: v or 0 for k, v in rows.items()}


@transaction.atomic
def change_total(variant, difference, user=None, note="Stock edited"):
    """Apply an edit of the total stock as a difference (so sales made meanwhile are not overwritten).
    Never goes below zero."""
    inventory = _locked_inventory(variant)
    if difference > 0:
        adjust(variant, difference, R.COUNT, user=user, note=note)
    elif difference < 0 and inventory.quantity:
        _take(variant, min(-difference, inventory.quantity), R.COUNT, user=user, note=note)
