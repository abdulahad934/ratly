from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.sitemaps import GenericSitemap
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path
from django.utils.functional import lazy
from django.views.static import serve
from rest_framework.routers import SimpleRouter

from apps.catalog.models import Category, Product
from apps.catalog.views import ProductViewSet
from apps.core.site import site

# The name from Settings, read when a page is shown
admin.site.site_header = admin.site.site_title = lazy(lambda: f"{site()['BRAND']['name']} administration", str)()
# Staff sign in through the admin panel's own rate-limited login page.
admin.site.login = staff_member_required(admin.site.login, login_url="/dashboard/login/")
handler403 = "apps.dashboard.views.auth.denied"

router = SimpleRouter()
router.register("products", ProductViewSet, basename="product")

sitemaps = {
    "products": GenericSitemap({"queryset": Product.objects.visible(), "date_field": "updated_at"}),
    "categories": GenericSitemap({"queryset": Category.objects.filter(parent=None, is_active=True)}),
}

urlpatterns = [
    path("admin/", admin.site.urls),
    path("dashboard/", include("apps.dashboard.urls")),
    path("account/", include("apps.accounts.urls")),
    path("payments/", include("apps.payments.urls")),
    path("newsletter/", include("apps.marketing.urls")),
    path("api/", include(router.urls)),
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="django.contrib.sitemaps.views.sitemap"),
    path("", include("apps.marketplace.urls")),
    path("", include("apps.core.urls")),
    path("", include("apps.catalog.urls")),
    path("", include("apps.cart.urls")),
    path("", include("apps.orders.urls")),
]
if settings.SERVE_MEDIA:
    urlpatterns.append(re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}))
