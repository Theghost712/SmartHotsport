from django.urls import path

from . import views

base = "businesses/<uuid:business_id>"

urlpatterns = [
    path(f"{base}/payments", views.PaymentsView.as_view(), name="payments"),
    path(
        f"{base}/payments/<uuid:payment_id>",
        views.PaymentDetailView.as_view(),
        name="payment-detail",
    ),
    path(
        f"{base}/payments/<uuid:payment_id>/refunds",
        views.RefundsView.as_view(),
        name="payment-refunds",
    ),
    path(f"{base}/merchant-account", views.MerchantAccountView.as_view(), name="merchant-account"),
    path(
        f"{base}/merchant-account/verify",
        views.MerchantAccountVerifyView.as_view(),
        name="merchant-account-verify",
    ),
    path("admin/transactions", views.AdminTransactionsView.as_view(), name="admin-transactions"),
    path(
        "admin/reconciliation/items/<uuid:item_id>/resolve",
        views.AdminReconciliationResolveView.as_view(),
        name="admin-reconciliation-resolve",
    ),
    path(
        "admin/reconciliation/<str:day>",
        views.AdminReconciliationView.as_view(),
        name="admin-reconciliation-day",
    ),
]
