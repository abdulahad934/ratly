"""AVENZO sells every product itself: products that belonged to a supplier company become the store's own.

Nothing is deleted. A supplier's product keeps its photos, options, prices, stock and order history; it keeps the
supplier's country as "ships from" when none was set, and one still waiting for approval becomes a hidden draft
for staff to check and publish.
"""
from django.db import migrations


def give_products_to_store(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    for product in Product.objects.filter(supplier__isnull=False).select_related("supplier"):
        if not product.ships_from:
            product.ships_from = product.supplier.country
        if product.status == "pending":
            product.status = "draft"
        product.supplier = None
        product.save(update_fields=["ships_from", "status", "supplier"])
    Product.objects.filter(status="pending").update(status="draft")


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0006_b2b_product_details"),
        ("marketplace", "0003_messaging_centre"),
    ]

    operations = [
        migrations.RunPython(give_products_to_store, migrations.RunPython.noop),
    ]
