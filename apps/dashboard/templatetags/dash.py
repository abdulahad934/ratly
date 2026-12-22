from datetime import date, datetime
from decimal import Decimal

from django import template
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from apps.core.templatetags.store import bdt, icon, thumb

register = template.Library()


@register.simple_tag
def stars(rating):
    return format_html('<span class="stars" role="img" aria-label="{} out of 5">{}</span>', rating, format_html_join(
        "", '<span{}>{}</span>', ((mark_safe(' class="on"') if n <= rating else "", icon("star", 14))
                                   for n in range(1, 6))))


@register.simple_tag(takes_context=True)
def cell(context, value):
    """One table cell from common.link / badge / money / image / plain values."""
    if isinstance(value, dict):
        if "href" in value:
            extra = ""
            if value["href"].startswith("http"):
                extra = mark_safe(' target="_blank" rel="noopener"')
            elif value.get("panel"):
                extra = mark_safe(" data-panel")
            text = format_html('<a class="cell-link" href="{}"{}>{}</a>', value["href"], extra, value["text"] or "-")
            if value.get("sub"):
                text = format_html('{}<small>{}</small>', text, value["sub"])
            photo = value.get("photo")
            if "tree" in value:
                toggle = (format_html('<button type="button" class="tree" data-tree="{}" aria-expanded="false" aria-label='
                                      '"Subcategories of {}">{}</button>', value["tree"], value["text"],
                                      icon("chevron-down", 15)) if value["tree"] else mark_safe('<span class="tree"></span>'))
                return format_html('<span class="rec">{}<span class="rec__text">{}</span></span>', toggle, text)
            if photo is None:
                return format_html('<span class="rec__text">{}</span>', text) if value.get("sub") else text
            picture = (format_html('<img class="thumb" src="{}" alt="" loading="lazy">', thumb(photo, 200)) if photo
                       else format_html('<span class="thumb thumb--empty">{}</span>', icon("image", 18)))
            return format_html('<span class="rec">{}<span class="rec__text">{}</span></span>', picture, text)
        if "switch" in value:
            return format_html('<form method="post" action="{}" class="cell-form" data-inline><input type="hidden" '
                               'name="csrfmiddlewaretoken" value="{}"><button class="switch-btn" role="switch" '
                               'aria-checked="{}" aria-label="{}"></button></form>', value["switch"],
                               get_token(context["request"]), "true" if value["on"] else "false", value["label"])
        if "move" in value:
            return format_html(
                '<form method="post" action="{}" class="cell-form" data-inline><input type="hidden" '
                'name="csrfmiddlewaretoken" value="{}"><button class="move move--up" name="move" value="up" '
                'aria-label="Move {} up"{}>{}</button><button class="move" name="move" value="down" '
                'aria-label="Move {} down"{}>{}</button></form>', value["move"], get_token(context["request"]),
                value["label"], mark_safe(" disabled") if value["first"] else "", icon("chevron-down", 15),
                value["label"], mark_safe(" disabled") if value["last"] else "", icon("chevron-down", 15))
        if "stars" in value:
            return stars(value["stars"])
        if "badge" in value:
            return format_html('<span class="pill pill--{}">{}</span>', value["badge"], value["text"])
        if "money" in value:
            return bdt(value["money"]) if value["money"] is not None else "-"
        if "image" in value:
            return format_html('<img class="thumb" src="{}" alt="" loading="lazy">', thumb(value["image"], 200))
        if "swatch" in value:
            return format_html('<span class="swatch" style="background:{}"></span> {}', value["swatch"], value["swatch"])
        if "muted" in value:
            return format_html('<span class="muted">{}</span>', value["muted"])
        if "delta" in value:
            n = value["delta"]
            return format_html('<span class="delta delta--{}">{}{}</span>', "up" if n > 0 else "down",
                               "+" if n > 0 else "", n)
        if "post" in value:
            request = context["request"]
            return format_html('<form method="post" action="{}"><input type="hidden" name="csrfmiddlewaretoken" '
                               'value="{}"><button class="btn btn--xs btn--outline">{}</button></form>',
                               value["post"], get_token(request), value["label"])
        if "changes" in value:
            return format_html('<details class="changes"><summary>{} change{}</summary><dl>{}</dl></details>',
                               len(value["changes"]), "" if len(value["changes"]) == 1 else "s",
                               format_html_join("", "<dt>{}</dt><dd><s>{}</s> {}</dd>",
                                                ((k.replace("_", " "), v[0] or "(empty)", v[1] or "(empty)")
                                                 for k, v in value["changes"].items())))
    if isinstance(value, datetime):
        return date_format(timezone.localtime(value) if timezone.is_aware(value) else value, "j M Y, g:i A")
    if isinstance(value, date):
        return date_format(value, "j M Y")
    if isinstance(value, Decimal):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if value is None or value == "":
        return "-"
    return value


@register.simple_tag(takes_context=True)
def sort_th(context, label, key, css=""):
    """A column heading that sorts the table; a second click reverses the order."""
    current = context.get("sort", "")
    params = context["request"].GET.copy()
    params.pop("page", None)
    params["sort"] = f"-{key}" if current == key else key
    arrow = "↑" if current == key else "↓" if current == f"-{key}" else ""
    state = "ascending" if current == key else "descending" if current == f"-{key}" else "none"
    return format_html('<th class="{}" aria-sort="{}"><a class="sort" href="?{}">{} <span aria-hidden="true">{}</span>'
                       '</a></th>', css, state, params.urlencode(), label, arrow)


@register.simple_tag
def change(value, invert=False):
    if value is None:
        return format_html('<span class="trend trend--none">No earlier data</span>')
    good = (value >= 0) != invert
    return format_html('<span class="trend trend--{}">{} {}%</span><span class="trend-note"> vs previous period</span>',
                       "up" if good else "down", icon("trending-up" if value >= 0 else "trending-down", 14),
                       f"{abs(value):g}")


@register.simple_tag
def trend(value, note="", invert=False):
    """A small "+12.4%" chip, shown only when there is an earlier period to compare with."""
    if not value:
        return ""
    good = (value > 0) != invert
    return format_html('<span class="trend trend--{}" title="{}">{}{:g}%<span class="sr-only"> {}</span></span>',
                       "up" if good else "down", note, "+" if value > 0 else "−", float(abs(value)), note)


@register.simple_tag
def delta(value, note="", invert=False, unit="%"):
    """"↑ 18.4% vs previous 30 days". invert=True when a rise is bad news (returns)."""
    if value is None:
        return format_html('<span class="delta-line"><span class="trend trend--none">No earlier data to compare</span></span>')
    good = (value >= 0) != invert if value else True
    arrow = "↑" if value > 0 else "↓" if value < 0 else "→"
    sign = "+" if value > 0 else "−" if value < 0 else ""
    return format_html('<span class="delta-line"><span class="trend trend--{}"><span aria-hidden="true">{}</span> {}{}{}</span>'
                       ' <span class="trend-note">{}</span></span>', "up" if good else "down", arrow, sign,
                       f"{float(abs(value)):g}", unit, note)


@register.filter
def num(value):
    """1248 -> 1,248"""
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return value


@register.filter
def short_bdt(value):
    from apps.dashboard.charts import short_money
    return short_money(value or 0)


@register.filter
def get_item(mapping, key):
    return mapping.get(key) if hasattr(mapping, "get") else None


@register.filter
def filesize(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


@register.filter
def from_timestamp(ts):
    return timezone.localtime(datetime.fromtimestamp(ts, tz=timezone.get_current_timezone()))


@register.filter
def widget_kind(bound_field):
    """check (one tick box), multi (tick boxes or radios), file, color or plain, for form layout."""
    from django import forms
    widget = bound_field.field.widget
    if isinstance(widget, forms.CheckboxInput):
        return "check"
    if isinstance(widget, (forms.CheckboxSelectMultiple, forms.RadioSelect)):
        return "multi"
    if isinstance(widget, forms.ClearableFileInput) or isinstance(widget, forms.FileInput):
        return "file"
    if isinstance(widget, forms.Textarea):
        return "textarea"
    return getattr(widget, "input_type", "") or "plain"
