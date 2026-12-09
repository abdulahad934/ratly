from django.urls import path

from . import views

app_name = "cart"
urlpatterns = [
    path("cart/", views.detail, name="detail"),
    path("cart/drawer/", views.drawer, name="drawer"),
    path("cart/add/", views.add, name="add"),
    path("cart/item/<int:item_id>/", views.update, name="update"),
    path("cart/coupon/", views.coupon, name="coupon"),
    path("wishlist/", views.wishlist, name="wishlist"),
    path("wishlist/<int:product_id>/", views.wishlist_toggle, name="wishlist_toggle"),
]
