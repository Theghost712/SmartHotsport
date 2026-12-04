from django.urls import path

from . import views

base = "businesses/<uuid:business_id>"

urlpatterns = [
    path(f"{base}/vouchers", views.VouchersView.as_view(), name="vouchers"),
    path(
        f"{base}/vouchers/<uuid:voucher_id>",
        views.VoucherDetailView.as_view(),
        name="voucher-detail",
    ),
    path(
        f"{base}/vouchers/<uuid:voucher_id>/suspend",
        views.VoucherSuspendView.as_view(),
        name="voucher-suspend",
    ),
    path(
        f"{base}/vouchers/<uuid:voucher_id>/restore",
        views.VoucherRestoreView.as_view(),
        name="voucher-restore",
    ),
    path(f"{base}/voucher-batches", views.BatchesView.as_view(), name="voucher-batches"),
    path(
        f"{base}/voucher-batches/<uuid:batch_id>",
        views.BatchDetailView.as_view(),
        name="voucher-batch-detail",
    ),
    path(
        f"{base}/voucher-batches/<uuid:batch_id>/pdf",
        views.BatchPdfView.as_view(),
        name="voucher-batch-pdf",
    ),
]
