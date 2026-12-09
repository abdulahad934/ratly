import logging

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Run the website with waitress (multi-threaded) plus the background worker. Used by start.bat."

    def add_arguments(self, parser):
        parser.add_argument("--port", type=int, default=8000)
        parser.add_argument("--host", default="127.0.0.1")
        parser.add_argument("--threads", type=int, default=8)

    def handle(self, *args, host, port, threads, **options):
        from waitress import serve

        from config.wsgi import application
        logging.getLogger("waitress").setLevel(logging.WARNING)
        if settings.JOBS_IN_PROCESS:
            from apps.dashboard.jobs import start_thread
            start_thread()
            self.stdout.write("Background jobs: running in this window.")
        self.stdout.write(f"Serving on http://{host}:{port}/")
        serve(application, host=host, port=port, threads=threads, ident=None)
