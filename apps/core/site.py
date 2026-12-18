"""The store's identity and rules, edited in Dashboard > Settings.

store_config.py supplies the starting values the first time. After that the database is the source,
cached so that pages do not query it on every request.
"""
import re

import store_config
from django.core.cache import cache
from django.db import OperationalError, ProgrammingError
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import home_sections

CACHE_KEY = "site-settings:v3"
FALLBACK_NAME = "Store"  # used while no brand name is set
PLACEHOLDER = re.compile(r"X{3,}|@example\.(com|org|net)$|^\+?880\s*0+$", re.I)


def real(value):
    """Contact details still holding a starting placeholder (+880 1XXX-XXXXXX, hello@example.com) are not shown."""
    value = (value or "").strip()
    return "" if PLACEHOLDER.search(value) else value


COLOR_KEYS = ["brand", "ink", "ivory", "beige", "sand", "gold", "gold_dark", "text", "muted"]


def initial_values():
    brand, contact, delivery = store_config.BRAND, store_config.CONTACT, store_config.DELIVERY
    return {
        "brand_name": brand["name"], "slogan": brand["slogan"], "description": brand["description"],
        "order_prefix": brand["order_prefix"], "announcements": "\n".join(store_config.ANNOUNCEMENTS),
        "footer_text": brand["slogan"], "contact_phone": contact["phone"], "contact_email": contact["email"],
        "contact_address": contact["address"], "contact_hours": contact["hours"],
        "facebook": contact.get("facebook", ""), "instagram": contact.get("instagram", ""),
        "whatsapp": contact.get("whatsapp", ""), "delivery_inside_dhaka": delivery["inside_dhaka"],
        "delivery_outside_dhaka": delivery["outside_dhaka"], "free_delivery_over": delivery["free_over"],
        "inside_dhaka_days": delivery["inside_dhaka_days"], "outside_dhaka_days": delivery["outside_dhaka_days"],
        "return_days": store_config.RETURN_DAYS, "unpaid_order_minutes": store_config.UNPAID_ORDER_MINUTES,
        **{f"color_{k}": store_config.COLORS[k] for k in COLOR_KEYS},
    }


def load_settings():
    from .models import SiteSettings
    return SiteSettings.objects.get_or_create(pk=1, defaults=initial_values())[0]


def build(s):
    """Plain dictionaries for templates and code (safe to cache)."""
    static_logo = store_config.BRAND.get("logo", "")
    return {
        "BRAND": {
            "name": (s.brand_name or "").strip() or FALLBACK_NAME, "slogan": s.slogan, "description": s.description, "order_prefix": s.order_prefix,
            "footer_text": s.footer_text, "logo_url": s.logo.url if s.logo else "", "logo_static": static_logo,
            "favicon_url": s.favicon.url if s.favicon else "", "share_image_url": s.share_image.url if s.share_image else "",
            "seo_title": s.seo_title, "seo_description": s.seo_description,
        },
        "HERO_AUTOPLAY": s.hero_autoplay,
        "APP": {"ios": s.app_store_url, "android": s.play_store_url},
        "COLORS": {k: getattr(s, f"color_{k}") for k in COLOR_KEYS},
        "ANNOUNCEMENTS": [line.strip() for line in s.announcements.splitlines() if line.strip()],
        "HOME_SECTIONS": home_sections.enabled(getattr(s, "home_sections", [])),
        "CONTACT": {
            "phone": real(s.contact_phone), "email": real(s.contact_email), "address": s.contact_address,
            "hours": s.contact_hours, "facebook": s.facebook, "instagram": s.instagram, "youtube": s.youtube,
            "tiktok": s.tiktok, "whatsapp": s.whatsapp,
        },
        "DELIVERY": {
            "inside_dhaka": s.delivery_inside_dhaka, "outside_dhaka": s.delivery_outside_dhaka,
            "free_over": s.free_delivery_over, "inside_dhaka_days": s.inside_dhaka_days,
            "outside_dhaka_days": s.outside_dhaka_days,
        },
        "RETURN_DAYS": s.return_days,
        "UNPAID_ORDER_MINUTES": s.unpaid_order_minutes,
        "VIP_SPEND": s.vip_spend,
        "TRACKING": {"pixel": s.facebook_pixel_id, "ga": s.google_analytics_id},
        "SMS": {"placed": s.sms_order_placed, "shipped": s.sms_order_shipped, "delivered": s.sms_order_delivered},
    }


def fallback():
    """Used before the first migration has created the table."""
    class Defaults:
        logo = favicon = share_image = None
        seo_title = seo_description = youtube = tiktok = facebook_pixel_id = google_analytics_id = ""
        app_store_url = play_store_url = ""
        hero_autoplay = True
        vip_spend = 20000
        sms_order_placed = sms_order_shipped = sms_order_delivered = False

    defaults = Defaults()
    for key, value in initial_values().items():
        setattr(defaults, key, value)
    return build(defaults)


def site():
    data = cache.get(CACHE_KEY)
    if data is None:
        try:
            data = build(load_settings())
        except (OperationalError, ProgrammingError):
            return fallback()
        cache.set(CACHE_KEY, data, 3600)
    return data


def clear():
    cache.delete(CACHE_KEY)


@receiver(post_save, sender="core.SiteSettings")
@receiver(post_delete, sender="core.SiteSettings")
def settings_changed(**kwargs):
    clear()
