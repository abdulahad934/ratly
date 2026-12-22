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
    from apps.accounts import phone, popup
    from . import seo
    return {
        **common,
        "SEO_INDEX": seo.indexable(request),  # base.html: canonical link, or "noindex" where search engines must not list
        "CANONICAL_URL": seo.canonical_url(request),
        "SEO_PAGE": seo.page_meta(request.path),  # the title and description staff wrote for a fixed page
        "SMS_READY": phone.ready(),
        # The Log In / Sign Up popup, on every shop page except the full sign-in pages
        "AUTH_POPUP": (None if request.user.is_authenticated or request.path.startswith("/account/")
                       else {"notice": popup.notice(request)}),
        "nav_categories": Category.objects.filter(parent=None, is_active=True).prefetch_related(
            Prefetch("children", Category.objects.filter(is_active=True), to_attr="menu_children")),
        "season": SimpleLazyObject(lambda: Collection.objects.filter(is_featured=True).first()),
        "cart_count": cart_count(request),
        "wishlist_ids": wishlist_ids(request),
    }
