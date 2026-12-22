from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import site  # noqa: F401  (clears the settings cache when they change)
        from django.db.models.signals import post_delete, post_save
        from . import seo
        from .models import SeoPage
        for signal in (post_save, post_delete):  # a changed page title shows straight away
            signal.connect(seo.clear_pages, sender=SeoPage, dispatch_uid=f"seo-pages-{signal is post_save}")
