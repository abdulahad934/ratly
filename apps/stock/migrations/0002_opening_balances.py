from django.db import migrations
from django.db.models import Sum


def opening(apps, schema_editor):
    Warehouse = apps.get_model("stock", "Warehouse")
    Movement = apps.get_model("stock", "StockMovement")
    Inventory = apps.get_model("catalog", "Inventory")
    warehouse = Warehouse.objects.filter(is_default=True).first() or Warehouse.objects.create(
        name="Main warehouse", code="MAIN", is_default=True)
    ledger = dict(Movement.objects.values("variant_id").annotate(t=Sum("change")).values_list("variant_id", "t")
                  .order_by())
    Movement.objects.bulk_create([
        Movement(variant_id=v, warehouse=warehouse, change=q - ledger.get(v, 0), balance_after=q, reason="opening",
                 note="Opening balance")
        for v, q in Inventory.objects.values_list("variant_id", "quantity") if q != ledger.get(v, 0)
    ], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [("stock", "0001_initial"), ("catalog", "0003_product_barcode_product_cost_price_and_more")]
    operations = [migrations.RunPython(opening, migrations.RunPython.noop)]
