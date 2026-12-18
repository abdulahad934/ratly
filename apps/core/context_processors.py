from django.conf import settings
from django.db.models import Prefetch
from django.utils.functional import SimpleLazyObject

from apps.cart.services import cart_count, wishlist_ids
from apps.catalog.models import Category, Collection

from .site import site


def store(request):
    if request.path.startswith("/admin/"):
        return {}
    data = site()
    from apps.accounts.google import configured
    from apps.accounts.social import configured as social_ready
    common = {**data, "SITE_URL": settings.SITE_URL, "GOOGLE_READY": configured(),
              "FACEBOOK_READY": social_ready("facebook"),
              "PREVIEW_MODE": settings.PREVIEW_MODE}
    if request.path.startswith("/dashboard/"):
        return common
    return {
        **common,
        "nav_categories": Category.objects.filter(parent=None, is_active=True).prefetch_related(
            Prefetch("children", Category.objects.filter(is_active=True), to_attr="menu_children")),
        "season": SimpleLazyObject(lambda: Collection.objects.filter(is_featured=True).first()),
        "cart_count": cart_count(request),
        "wishlist_ids": wishlist_ids(request),
    }
