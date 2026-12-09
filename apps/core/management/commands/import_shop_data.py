"""Load a file made by export_shop_data into a new, empty database (after "migrate").
Refuses to run when the database already has accounts or orders, so live data can never be overwritten."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.orders.models import Order
from apps.stock.models import Warehouse


class Command(BaseCommand):
    help = "Import a file made by export_shop_data into a new, empty database."

    def add_arguments(self, parser):
        parser.add_argument("file")

    def handle(self, *args, file, **options):
        if get_user_model().objects.exists() or Order.objects.exists():
            raise CommandError("This database already has accounts or orders. Import only into a new, empty database.")
        with transaction.atomic():
            # "migrate" creates the standard roles and the main warehouse; the file has the shop's own copies
            # (with their original IDs), so the automatic ones are removed first.
            Group.objects.all().delete()
            Warehouse.objects.all().delete()
            call_command("loaddata", file, verbosity=1)
        self.stdout.write(self.style.SUCCESS("Import finished. Run 'manage.py check_stock' to confirm stock levels."))
