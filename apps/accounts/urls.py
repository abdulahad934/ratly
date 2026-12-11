from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy

from . import google, social, views

app_name = "accounts"
urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("login/code/", views.login_verify, name="login_verify"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("", views.dashboard, name="dashboard"),
    path("orders/", views.orders, name="orders"),
    path("details/", views.profile, name="profile"),
    path("addresses/", views.addresses, name="addresses"),
    path("addresses/new/", views.address_edit, name="address_new"),
    path("addresses/<int:pk>/", views.address_edit, name="address_edit"),
    path("addresses/<int:pk>/delete/", views.address_delete, name="address_delete"),
    path("password/", views.password, name="password"),
    path("google/start/", google.start, name="google_start"),
    path("google/callback/", google.callback, name="google_callback"),
    path("google/disconnect/", google.disconnect, name="google_disconnect"),
    path("social/<slug:provider>/start/", social.start, name="social_start"),
    path("social/<slug:provider>/callback/", social.callback, name="social_callback"),
    path("social/<slug:provider>/disconnect/", social.disconnect, name="social_disconnect"),
    path("verify/", views.verify_sent, name="verify_sent"),
    path("verify/resend/", views.verify_resend, name="verify_resend"),
    path("verify/<uidb64>/<token>/", views.verify_email, name="verify_email"),
    path("data-deletion/", views.data_deletion, name="data_deletion"),
    path("password-reset/", views.PasswordResetView.as_view(), name="password_reset"),
    path("password-reset/sent/", auth.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset_done.html"), name="password_reset_done"),
    path("password-reset/<uidb64>/<token>/", auth.PasswordResetConfirmView.as_view(
        template_name="accounts/password_reset_confirm.html", success_url=reverse_lazy("accounts:login")),
        name="password_reset_confirm"),
]
