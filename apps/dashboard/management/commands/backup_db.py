from django.core.management.base import BaseCommand

from apps.dashboard.backup import make_backup


class Command(BaseCommand):
    help = "Make a database backup now (kept in backups/automatic, newest 14)."

    def handle(self, *args, **options):
        self.stdout.write(f"Saved {make_backup()}")
