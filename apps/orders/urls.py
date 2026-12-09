from django.urls import path

from . import views

app_name = "orders"
urlpatterns = [
    path("checkout/", views.checkout, name="checkout"),
    path("track-order/", views.track, name="track"),
    path("order/<uuid:token>/", views.detail, name="detail"),
    path("order/<uuid:token>/cancel/", views.cancel, name="cancel"),
]
