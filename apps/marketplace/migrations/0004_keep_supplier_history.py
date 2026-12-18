"""Before the supplier tables are removed, keep what customers and staff still need from them.

- A quote a supplier sent keeps the supplier's name (Quote.from_name), so the customer's quotation history reads
  the same. The store's own quotes have an empty from_name.
- A conversation keeps the name of whoever answered it (Conversation.supplier_name).
- Supplier companies and verification applications, if there are any, are written to a JSON file in
  PRIVATE_DIR/archive (never public) before their tables go. Verification document files are left where they are.
"""
import json

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def keep_history(apps, schema_editor):
    Quote = apps.get_model("marketplace", "Quote")
    Conversation = apps.get_model("marketplace", "Conversation")
    Company = apps.get_model("marketplace", "SupplierCompany")
    Application = apps.get_model("marketplace", "VerificationApplication")
    for quote in Quote.objects.filter(supplier__isnull=False).select_related("supplier"):
        quote.from_name = quote.supplier.name[:150]
        quote.save(update_fields=["from_name"])
    for conversation in Conversation.objects.filter(supplier__isnull=False, supplier_name="").select_related("supplier"):
        conversation.supplier_name = conversation.supplier.name[:150]
        conversation.save(update_fields=["supplier_name"])
    companies = list(Company.objects.values())
    applications = list(Application.objects.values())
    if companies or applications:
        folder = settings.PRIVATE_DIR / "archive"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"suppliers-{timezone.now():%Y%m%d-%H%M%S}.json"
        path.write_text(json.dumps({"supplier_companies": companies, "verification_applications": applications},
                                   default=str, indent=2), encoding="utf-8")


class Migration(migrations.Migration):

    dependencies = [
        ("marketplace", "0003_messaging_centre"),
        ("catalog", "0007_store_owns_every_product"),
    ]

    operations = [
        migrations.AddField(
            model_name="quote",
            name="from_name",
            field=models.CharField(blank=True, max_length=150, verbose_name="sent by"),
        ),
        migrations.RunPython(keep_history, migrations.RunPython.noop),
    ]
