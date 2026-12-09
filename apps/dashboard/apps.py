from django.apps import AppConfig
from django.db.models.signals import post_migrate


class DashboardConfig(AppConfig):
    name = "apps.dashboard"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import audit  # noqa: F401  (sign-in history signals)
        from .roles import ensure_roles
        post_migrate.connect(ensure_roles, sender=self)
