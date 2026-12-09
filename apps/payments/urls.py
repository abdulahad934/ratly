from django.urls import path

from . import views

app_name = "payments"
urlpatterns = [
    path("<uuid:token>/pay/", views.pay, name="pay"),
    path("callback/<str:reference>/", views.callback, name="callback"),
]
