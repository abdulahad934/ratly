"""Conversations the store answered show the store's current name, so they no longer keep a copy of an old one.

Only the store's own former names are cleared. Names of former sellers, messages and every customer detail stay.
"""
from django.db import migrations

FORMER_STORE_NAMES = ["FASHION STORE", "AVENZO"]


def use_current_name(apps, schema_editor):
    apps.get_model("marketplace", "Conversation").objects.filter(
        supplier_name__in=FORMER_STORE_NAMES).update(supplier_name="")


class Migration(migrations.Migration):
    dependencies = [("marketplace", "0006_message_edit_delete")]

    operations = [migrations.RunPython(use_current_name, migrations.RunPython.noop)]
