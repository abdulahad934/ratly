"""Removes the setup placeholder "Demo product. Replace with the real fabric and care details." from the More details
of products, so the product page never shows instructions meant for staff (2026-12). Only that exact sentence is
cleared; any text staff wrote is left alone. Undoing changes nothing."""
from django.db import migrations

PLACEHOLDER = "Demo product. Replace with the real fabric and care details."


def clear(apps, schema_editor):
    apps.get_model("catalog", "Product").objects.filter(details=PLACEHOLDER).update(details="")


class Migration(migrations.Migration):
    dependencies = [("catalog", "0012_sneakers_department")]
    operations = [migrations.RunPython(clear, migrations.RunPython.noop)]
