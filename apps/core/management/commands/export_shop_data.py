"""Write every record (accounts, orders, products, settings, logs...) to one JSON file, keeping the original IDs.
Used to move the shop from one database to another, for example from SQLite on this computer to PostgreSQL on the
server. The file contains customer data and password hashes: keep it private and delete it after the move."""
from django.core.management import call_command
from django.core.management.base import BaseCommand

# Rebuilt by Django itself on the new database, so they are left out.
EXCLUDE = ["contenttypes", "auth.permission", "sessions", "admin.logentry"]


class Command(BaseCommand):
    help = "Export all shop data to a JSON file for moving to another database."

    def add_arguments(self, parser):
        parser.add_argument("file", help="Where to write the data, for example shop-data.json")

    def handle(self, *args, file, **options):
        call_command("dumpdata", natural_foreign=True, exclude=EXCLUDE, indent=1, output=file, verbosity=0)
        self.stdout.write(self.style.SUCCESS(f"Shop data written to {file}. It holds customer data: keep it private."))
