from django.urls import path

from . import views

urlpatterns = [
    path("p/ping", views.ping, name="portal-ping"),
    path("p/api/vouchers/check", views.api_voucher_check, name="portal-voucher-check"),
    path(
        "p/api/vouchers/<str:code>/remaining",
        views.api_voucher_remaining,
        name="portal-voucher-remaining",
    ),
    path("p/api/payments", views.api_payment_start, name="portal-payment-start"),
    path("p/api/payments/<str:reference>", views.api_payment_status, name="portal-payment-status"),
    path("p/<uuid:location_id>/", views.portal_page, name="portal-page"),
    path("p/<uuid:location_id>/terms", views.terms_page, name="portal-terms"),
    path("p/<uuid:location_id>/logo.png", views.portal_logo, name="portal-logo"),
    path(
        "p/<uuid:location_id>/router-login.html",
        views.router_login_page,
        name="portal-router-login",
    ),
]
