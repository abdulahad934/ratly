from django import template

from apps.marketplace.menu import icon_for

register = template.Library()


def plural(unit, n):
    if n == 1:
        return unit
    return unit + ("es" if unit.endswith(("x", "s", "ch")) else "s")


@register.filter
def units(product, n=None):
    """'10 pieces', '1 pair': a quantity in the product's unit (the MOQ when no number is given)."""
    n = product.moq if n in (None, "") else int(n)
    return f"{n:,} {plural(product.get_unit_display(), n)}"


@register.filter
def unit_name(product):
    return product.get_unit_display()


@register.filter
def category_icon(name):
    return icon_for(str(name))
