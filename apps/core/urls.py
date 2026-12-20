from django.urls import path
from django.views.generic import TemplateView

from . import views

app_name = "core"
urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.page, {"slug": "about"}, name="about"),
    path("contact/", views.contact, name="contact"),
    path("privacy-policy/", views.page, {"slug": "privacy"}, name="privacy"),
    path("returns/", views.page, {"slug": "returns"}, name="returns"),
    path("delivery/", views.page, {"slug": "delivery"}, name="delivery"),
    path("terms/", views.page, {"slug": "terms"}, name="terms"),
    path("size-guide/", views.size_guide, name="size_guide"),
    path("help/", TemplateView.as_view(template_name="core/help.html"), name="help"),
    path("newsletter/", views.newsletter, name="newsletter"),
    path("rail/piece/<int:pk>/", views.rail_piece, name="rail_piece"),
    path("rail/preview/<int:pk>/", views.rail_preview, name="rail_preview"),
    path("robots.txt", views.robots),
]
