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
    from apps.accounts.google import configured, problem
    from apps.accounts.social import buttons
    common = {**data, "SITE_URL": settings.SITE_URL, "GOOGLE_READY": configured(),
              "SOCIAL_BUTTONS": SimpleLazyObject(buttons),
              "PREVIEW_MODE": settings.PREVIEW_MODE}
    if request.path.startswith("/dashboard/"):
        # On the staff sign-in page, say what is wrong with half-entered Google settings (never the values).
        issue = problem()
        common["GOOGLE_PROBLEM"] = "" if issue.endswith("are not set.") else issue
        return common
    return {
        **common,
        "nav_categories": Category.objects.filter(parent=None, is_active=True).prefetch_related(
            Prefetch("children", Category.objects.filter(is_active=True), to_attr="menu_children")),
        "season": SimpleLazyObject(lambda: Collection.objects.filter(is_featured=True).first()),
        "cart_count": cart_count(request),
        "wishlist_ids": wishlist_ids(request),
    }
