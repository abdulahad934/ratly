"""Adds Sneakers as the first department, with twelve style subcategories (2026-12), to a shop that is already a
footwear store (it has a department that needs a size). A new or empty database is left alone: there the
footwear_store command sets everything up, Sneakers included.

Only adds: a category that already has one of these web addresses is left as it is, and no product is moved.
Staff place products in a style from the product form. Undoing removes only the categories that are still empty.
The list is copied here (see apps/catalog/sneakers.py) so this migration never changes with later code.
"""
from django.db import migrations

DEPARTMENT = {"slug": "sneakers", "name": "Sneakers", "description": "Court, canvas, suede, skate, basketball and "
              "running sneakers in EU sizes."}
STYLES = [  # (web address, name, menu heading)
    ("sneakers-retro-court-gum-sole", "Retro Court & Gum-Sole", "Court & classic"),
    ("sneakers-classic-court-leather", "Classic Court & Leather", "Court & classic"),
    ("sneakers-suede", "Suede Sneakers", "Court & classic"),
    ("sneakers-canvas", "Canvas Sneakers", "Court & classic"),
    ("sneakers-platform", "Platform Sneakers", "Statement"),
    ("sneakers-chunky-layered", "Chunky & Layered Sneakers", "Statement"),
    ("sneakers-skate", "Skate Sneakers", "Sport"),
    ("sneakers-basketball", "Basketball Sneakers", "Sport"),
    ("sneakers-running-mesh", "Running & Mesh Sneakers", "Sport"),
    ("sneakers-walking-training", "Walking & Training Sneakers", "Sport"),
    ("sneakers-slip-on", "Slip-On Sneakers", "Everyday"),
    ("sneakers-everyday", "Everyday Sneakers", "Everyday"),
]


def add(apps, schema_editor):
    Category = apps.get_model("catalog", "Category")
    if not Category.objects.filter(needs_size=True).exclude(slug=DEPARTMENT["slug"]).exists():
        return  # not a footwear store (yet)
    department = Category.objects.filter(slug=DEPARTMENT["slug"]).first()
    if department is None:
        department = Category.objects.create(
            slug=DEPARTMENT["slug"], name=DEPARTMENT["name"], description=DEPARTMENT["description"],
            needs_size=True, is_active=True, order=0)
    for order, (slug, name, group) in enumerate(STYLES, 1):
        if not Category.objects.filter(slug=slug).exists():
            Category.objects.create(slug=slug, name=name, parent=department, group=group, style="sneakers",
                                    is_active=True, order=order)


def remove(apps, schema_editor):
    Category = apps.get_model("catalog", "Category")
    Category.objects.filter(slug__in=[s for s, _, _ in STYLES], products__isnull=True).delete()
    Category.objects.filter(slug=DEPARTMENT["slug"], products__isnull=True, children__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("catalog", "0011_product_cut")]
    operations = [migrations.RunPython(add, remove)]
