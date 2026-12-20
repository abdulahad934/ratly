"""Creates the three homepage hero campaigns (Men's Shoes, Women's Shoes, Sandals & Slides).

Dry run by default; --apply writes. A campaign set up earlier is left as the owner edited it (--reset puts the original
text, pictures and link back). A hero banner that already leads to the same place is reused instead of adding another.
On the first run the other live hero banners are switched off, never deleted.
"""
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.core.models import Banner

PICTURES = settings.BASE_DIR / "static" / "img" / "hero"
CAMPAIGNS = [
    {"setup_key": "men", "title": "Men\u2019s Shoes", "tab_label": "Men", "button_text": "Shop Men", "link": "/shop/men/",
     "subtitle": "Formal shoes, loafers and everyday sneakers.", "text_tone": Banner.Tone.LIGHT},
    {"setup_key": "women", "title": "Women\u2019s Shoes", "tab_label": "Women", "button_text": "Shop Women",
     "link": "/shop/women/", "subtitle": "Flats, heels and everyday sneakers.", "text_tone": Banner.Tone.DARK},
    {"setup_key": "sandals", "title": "Sandals & Slides", "tab_label": "Sandals", "button_text": "Shop Sandals",
     "link": "/shop/footwear/?style=sandals", "subtitle": "Open-toe sandals and easy slip-on slides.",
     "text_tone": Banner.Tone.DARK},
]


class Command(BaseCommand):
    help = "Sets up the three homepage hero campaigns (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write the changes.")
        parser.add_argument("--reset", action="store_true", help="Also put campaigns edited since then back to the original.")

    @transaction.atomic
    def handle(self, *args, apply=False, reset=False, **options):
        heroes = Banner.objects.filter(placement=Banner.Placement.HERO)
        first_run = not heroes.exclude(setup_key="").exists()
        kept = []
        for order, values in enumerate(CAMPAIGNS, 1):
            key = values["setup_key"]
            banner = heroes.filter(setup_key=key).first()
            if banner and not reset:
                kept.append(banner.pk)
                self.stdout.write(f"unchanged: {banner.title} (banner {banner.pk})")
                continue
            banner = banner or heroes.filter(setup_key="", link=values["link"]).first()
            self.stdout.write(f"update banner {banner.pk}: {banner.title} -> {values['title']}" if banner
                              else f"new banner: {values['title']}")
            if not apply:
                continue
            banner = banner or Banner(placement=Banner.Placement.HERO)
            for field, value in values.items():
                setattr(banner, field, value)
            banner.eyebrow, banner.mobile_image = "", ""
            banner.order, banner.is_active, banner.starts_at, banner.ends_at = order, True, None, None
            for field, picture in (("image", "studio"), ("product_image", "shoe")):
                # Saved as they are: the field re-encodes uploads, and these are already finished WebP files.
                content = ContentFile((PICTURES / f"{key}-{picture}.webp").read_bytes())
                getattr(banner, field).save(f"{key}-{picture}.webp", content, save=False)
            banner.save()
            kept.append(banner.pk)
        if first_run:
            reused = [c["link"] for c in CAMPAIGNS]
            for other in heroes.filter(is_active=True).exclude(pk__in=kept):
                if not apply and other.link in reused:
                    continue
                self.stdout.write(f"switch off banner {other.pk}: {other.title}")
                if apply:
                    other.is_active = False
                    other.save(update_fields=["is_active"])
        self.stdout.write("Done." if apply else "Dry run: nothing was changed. Add --apply to write.")
