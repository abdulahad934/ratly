from django.urls import path

from . import views

app_name = "catalog"
urlpatterns = [
    path("shop/<slug:slug>/", views.category, name="category"),
    path("new-arrivals/", views.new_arrivals, name="new"),
    path("best-sellers/", views.best_sellers, name="best"),
    path("popular/", views.popular, name="popular"),
    path("sale/", views.sale, name="sale"),
    path("wholesale/", views.wholesale, name="wholesale"),
    path("dropshipping/", views.dropshipping, name="dropshipping"),
    path("search/", views.search, name="search"),
    path("search/suggest/", views.suggest, name="suggest"),
    path("collections/<slug:slug>/", views.collection, name="collection"),
    path("product/<slug:slug>/", views.product, name="product"),
    path("product/<slug:slug>/quick-view/", views.quick_view, name="quick_view"),
    path("product/<slug:slug>/size/", views.size_picker, name="size_picker"),
    path("product/<slug:slug>/review/", views.add_review, name="review"),
]
