from django.conf import settings
from django.utils.functional import SimpleLazyObject

from .menu import category_menu


def market(request):
    """The category menu (cached) and the unread message count. Both load only when used."""
    if request.path.startswith(("/admin/", "/dashboard/")):
        return {}

    def unread():
        from .trade import unread_count
        return unread_count(request.user)

    def pay_methods():  # only the ways a customer can actually pay at checkout right now
        from apps.payments.gateways import payment_methods
        return [m["label"] for m in payment_methods() if m["available"]]

    return {"MENU": SimpleLazyObject(category_menu), "UNREAD": SimpleLazyObject(unread),
            "PAY_METHODS": SimpleLazyObject(pay_methods), "CARD_AUTOPLAY": settings.MARKET_CARD_HOVER_AUTOPLAY}
