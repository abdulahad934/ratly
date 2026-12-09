from django.core.management.base import BaseCommand

from apps.dashboard.jobs import run_due, worker_loop


class Command(BaseCommand):
    help = "Run background jobs and scheduled tasks. In production keep one running (systemd, supervisor...)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Run the jobs that are due, then stop")

    def handle(self, *args, once=False, **options):
        if once:
            self.stdout.write(f"Ran {run_due(limit=1000)} job(s).")
            return
        self.stdout.write("Worker running. Press Ctrl+C to stop.")
        try:
            worker_loop()
        except KeyboardInterrupt:
            pass
