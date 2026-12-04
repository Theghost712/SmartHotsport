from django.urls import path

from . import views

base = "businesses/<uuid:business_id>/customers"

urlpatterns = [
    path(base, views.CustomersView.as_view(), name="customers"),
    path(
        f"{base}/<uuid:customer_id>/block", views.CustomerBlockView.as_view(), name="customer-block"
    ),
    path(
        f"{base}/<uuid:customer_id>/export",
        views.CustomerExportView.as_view(),
        name="customer-export",
    ),
    path(
        f"{base}/<uuid:customer_id>/personal-data",
        views.CustomerPersonalDataView.as_view(),
        name="customer-personal-data",
    ),
]
