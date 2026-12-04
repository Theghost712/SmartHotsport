from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("csrf", views.CsrfView.as_view(), name="csrf"),
    path("register", views.RegisterView.as_view(), name="register"),
    path("phone/request-code", views.RequestPhoneCodeView.as_view(), name="phone-request-code"),
    path("phone/verify", views.VerifyPhoneView.as_view(), name="phone-verify"),
    path("login", views.LoginView.as_view(), name="login"),
    path("logout", views.LogoutView.as_view(), name="logout"),
    path("me", views.MeView.as_view(), name="me"),
    path("password/reset", views.PasswordResetRequestView.as_view(), name="password-reset"),
    path(
        "password/reset/confirm",
        views.PasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
    path("2fa/setup", views.TotpSetupView.as_view(), name="totp-setup"),
    path("2fa/confirm", views.TotpConfirmView.as_view(), name="totp-confirm"),
]
