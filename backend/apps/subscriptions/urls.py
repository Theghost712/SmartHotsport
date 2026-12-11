from django.urls import path

from . import views

urlpatterns = [
    path(
        "businesses/<uuid:business_id>/subscription",
        views.BusinessSubscriptionView.as_view(),
        name="business-subscription",
    ),
    path("admin/plans", views.AdminPlansView.as_view(), name="admin-plans"),
    path(
        "admin/businesses/<uuid:business_id>/subscription",
        views.AdminSubscriptionView.as_view(),
        name="admin-business-subscription",
    ),
]
