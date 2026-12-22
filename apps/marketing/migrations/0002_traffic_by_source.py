from django.conf import settings
from django.db import migrations, models


def name_the_source(apps, schema_editor):
    """Visits counted so far came from the website this database belongs to: this computer, a preview or the store."""
    from apps.marketing.traffic import bare_host, is_local
    source = "preview" if settings.PREVIEW_MODE else "local" if is_local(bare_host(settings.SITE_URL)) else "public"
    apps.get_model("marketing", "DailyVisit").objects.update(source=source)


SOURCES = [("public", "Public store"), ("preview", "Preview website"), ("local", "This computer (local)")]


class Migration(migrations.Migration):
    dependencies = [("marketing", "0001_initial")]

    operations = [
        migrations.AddField("dailyvisit", "source", models.CharField(choices=SOURCES, default="public", max_length=10)),
        migrations.AddField("dailyvisit", "page_views", models.PositiveIntegerField(
            blank=True, help_text="Empty: not recorded yet on that day.", null=True)),
        migrations.AlterField("dailyvisit", "day", models.DateField()),
        migrations.AddConstraint("dailyvisit", models.UniqueConstraint(
            fields=("day", "source"), name="one_visit_row_per_day_and_source")),
        migrations.CreateModel("VisitReturn", [
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("day", models.DateField()),
            ("source", models.CharField(choices=SOURCES, max_length=10)),
            ("previous", models.DateField()),
            ("visitors", models.PositiveIntegerField(default=0)),
        ], options={"constraints": [models.UniqueConstraint(
            fields=("day", "source", "previous"), name="one_return_row_per_day")]}),
        migrations.RunPython(name_the_source, migrations.RunPython.noop, elidable=False),
    ]
