"""The fixed pages whose search engine title and description staff can write (empty = the page's own text), and
the right to edit them for the roles that already edit the shop's pages (core.change_page). Nothing else changes."""
from django.db import migrations

PAGES = [
    ("/new-arrivals/", "New Arrivals"), ("/sale/", "Offers"), ("/best-sellers/", "Best Sellers"),
    ("/popular/", "Popular Products"), ("/about/", "About us"), ("/contact/", "Contact us"),
    ("/delivery/", "Delivery"), ("/returns/", "Returns and refunds"), ("/privacy-policy/", "Privacy policy"),
    ("/terms/", "Terms and conditions"), ("/size-guide/", "Size guide"), ("/help/", "Help Center"),
]


def add(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    config = apps.get_app_config("core")
    config.models_module = True
    create_permissions(config, apps=apps, verbosity=0)
    config.models_module = None
    SeoPage = apps.get_model("core", "SeoPage")
    for path, name in PAGES:
        SeoPage.objects.get_or_create(path=path, defaults={"name": name})
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    new = list(Permission.objects.filter(content_type__app_label="core", codename__endswith="_seopage"))
    for group in Group.objects.filter(permissions__content_type__app_label="core",
                                      permissions__codename="change_page").distinct():
        group.permissions.add(*new)


class Migration(migrations.Migration):
    dependencies = [("core", "0010_seo"), ("auth", "0012_alter_user_first_name_max_length"),
                    ("contenttypes", "0002_remove_content_type_name")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
