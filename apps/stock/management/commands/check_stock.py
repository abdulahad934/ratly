from django.core.management.base import BaseCommand

from apps.stock.services import reconcile_all


class Command(BaseCommand):
    help = "Bring the warehouse ledger in line with stock changed outside the dashboard (imports, scripts)."

    def handle(self, *args, **options):
        self.stdout.write(f"Corrected {reconcile_all()} product option(s).")
