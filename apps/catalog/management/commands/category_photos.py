"""Give the gadget categories their "Categories for you" photo (apps/catalog/category_photos/).

Only categories without a photo get one: a photo uploaded in the dashboard is never replaced.
Dry run by default; add --apply to save.
"""
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand

from apps.catalog.models import Category

FOLDER = Path(__file__).resolve().parents[2] / "category_photos"


class Command(BaseCommand):
    help = "Set the bundled gadget category photos on categories that have none."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Save the changes (otherwise only report them).")

    def handle(self, *args, apply=False, **options):
        changed = 0
        for path in sorted(FOLDER.glob("*.jpg")):
            category = Category.objects.filter(slug=path.stem).first()
            if category is None:
                self.stdout.write(f"skip {path.name}: no category with the address '{path.stem}'")
                continue
            if category.image:
                self.stdout.write(f"keep {category.name}: it already has a photo")
                continue
            changed += 1
            self.stdout.write(f"{'set' if apply else 'would set'} {category.name} <- {path.name}")
            if apply:
                with path.open("rb") as fh:
                    category.image.save(path.name, File(fh), save=True)
        if apply and changed:
            from apps.marketplace import menu
            menu.clear()
        self.stdout.write(self.style.SUCCESS(f"{changed} categor{'y' if changed == 1 else 'ies'} "
                                             f"{'updated' if apply else 'to update (dry run, add --apply)'}."))
