from django.apps import AppConfig


class MarketplaceConfig(AppConfig):
    name = "apps.marketplace"
    verbose_name = "Customer messages and quotations"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from .menu import connect
        connect()
