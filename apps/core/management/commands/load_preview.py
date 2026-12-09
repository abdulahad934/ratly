"""Prepare a preview website from the demo snapshot in deploy/render/preview/ (made by make_preview_snapshot.py):
- copies the demo photos into MEDIA_ROOT (every build: files on Render's free plan do not survive a restart, but
  files made during the build do);
- loads the demo catalogue into the database, only when the database has no products, accounts or orders.
Only runs with PREVIEW_MODE=True, so it can never touch a real shop's data."""
import shutil
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.catalog.models import Product
from apps.orders.models import Order

SNAPSHOT = Path(settings.BASE_DIR) / "deploy" / "render" / "preview"


class Command(BaseCommand):
    help = "Load the demo snapshot into a preview website (PREVIEW_MODE=True only)."

    def handle(self, *args, **options):
        if not settings.PREVIEW_MODE:
            raise CommandError("load_preview only runs on a preview website (PREVIEW_MODE=True).")
        photos, data = SNAPSHOT / "photos", SNAPSHOT / "data.json"
        if not photos.is_dir() or not data.is_file():
            raise CommandError(f"Demo snapshot missing in {SNAPSHOT}. Run deploy/render/make_preview_snapshot.py.")
        shutil.copytree(photos, settings.MEDIA_ROOT, dirs_exist_ok=True)
        count = sum(1 for p in photos.rglob("*") if p.is_file())
        self.stdout.write(f"Copied {count} demo photos to {settings.MEDIA_ROOT}.")
        if Product.objects.exists() or get_user_model().objects.exists() or Order.objects.exists():
            self.stdout.write("The database already has data: demo catalogue not loaded again.")
            return
        call_command("import_shop_data", str(data))
