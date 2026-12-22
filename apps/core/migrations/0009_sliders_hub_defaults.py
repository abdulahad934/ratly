"""The Shop Collections tiles and homepage product rows as they were before they became editable: same texts, same
order, automatic products and a 5-second pace. Nothing else is touched."""
from django.db import migrations

TILES = [
    ("sneakers", "Sneakers Collection", "Court, canvas and running styles", False),
    ("men", "Men’s Collection", "Formal shoes and sneakers", True),
    ("women", "Women’s Collection", "Heels, flats and sandals", False),
]


def add(apps, schema_editor):
    Showcase = apps.get_model("core", "Showcase")
    ProductRow = apps.get_model("core", "ProductRow")
    for n, (key, title, subtitle, dark) in enumerate(TILES):
        Showcase.objects.get_or_create(key=key, defaults={"title": title, "subtitle": subtitle, "dark": dark, "order": n})
    for key in ("shop_new", "shop_deals"):
        ProductRow.objects.get_or_create(key=key)


class Migration(migrations.Migration):
    dependencies = [("core", "0008_sliders_hub")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
