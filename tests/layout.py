"""Test helper: switch optional homepage sections on, on top of the default store homepage."""
from apps.core import home_sections
from apps.core.site import clear as clear_site_cache, load_settings


def switch_on(*keys):
    site = load_settings()
    site.home_sections = [{"key": s["key"], "on": s["on"] or s["key"] in keys} for s in home_sections.default()]
    site.save()
    clear_site_cache()
