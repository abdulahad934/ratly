import re
from decimal import Decimal
from functools import lru_cache

from django import template
from django.conf import settings
from django.core.files.storage import default_storage
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from PIL import Image

from apps.core.fields import make_thumb

register = template.Library()


@lru_cache(maxsize=None)
def _icon_body(name):
    svg = (settings.BASE_DIR / "static" / "icons" / f"{name}.svg").read_text(encoding="utf8")
    return re.search(r"<svg.*?>(.*)</svg>", svg, re.S).group(1).strip()


@register.simple_tag
def icon(name, size=20):
    """Inline Lucide icon: {% icon "heart" 24 %}"""
    return format_html(
        '<svg class="icon" width="{0}" height="{0}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{1}</svg>',
        size, mark_safe(_icon_body(name)),
    )


@register.filter
def bdt(value):
    """1234567.5 -> ৳12,34,567.50 (South Asian digit grouping)."""
    if value in (None, ""):
        return ""
    value = Decimal(value).quantize(Decimal("0.01"))
    sign, value = ("-", -value) if value < 0 else ("", value)
    whole, frac = str(value).split(".")
    head, tail = whole[:-3], whole[-3:]
    if head:
        tail = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," + tail
    return f"{sign}৳{tail}" + (f".{frac}" if frac != "00" else "")


@register.filter
def thumb(image, width):
    """URL of a resized WebP copy (recreated here if it is missing)."""
    if not image:
        return ""
    name = f"cache/{width}/{image.name}"
    if not default_storage.exists(name):
        try:
            with default_storage.open(image.name) as f:
                make_thumb(Image.open(f), image.name, width)
        except (OSError, ValueError):
            return image.url
    return default_storage.url(name)


@register.simple_tag(takes_context=True)
def query(context, **changes):
    """Current query string with some keys changed (None or '' removes a key)."""
    params = context["request"].GET.copy()
    if "page" not in changes:
        params.pop("page", None)
    for key, value in changes.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return "?" + params.urlencode()


@register.filter
def times(number):
    return range(round(number or 0))


@register.filter
def simple_text(text):
    """Owner-written page text: blank lines make paragraphs, '## ' a heading, '- ' a list. Everything is escaped."""
    from django.utils.html import escape
    normalised = str(text).replace("\r\n", "\n")
    blocks, html = [b.strip() for b in normalised.split("\n\n") if b.strip()], []
    for block in blocks:
        lines = [line.rstrip() for line in block.split("\n")]
        if block.startswith("## "):
            html.append(f"<h2>{escape(lines[0][3:].strip())}</h2>")
            lines = lines[1:]
            if not lines:
                continue
        if all(line.startswith("- ") for line in lines):
            html.append("<ul>" + "".join(f"<li>{escape(line[2:].strip())}</li>" for line in lines) + "</ul>")
        else:
            html.append("<p>" + "<br>".join(escape(line) for line in lines) + "</p>")
    return mark_safe("".join(html))


@register.simple_tag
def product_schema(product, rating=None):
    """schema.org Product data for the product page: the displayed BDT price and the real stock (apps/core/seo.py)."""
    from apps.core import seo
    return mark_safe(seo.json_ld(seo.product_data(product, rating)))
