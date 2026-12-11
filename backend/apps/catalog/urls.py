from django.urls import path

from . import views

urlpatterns = [
    path("businesses/<uuid:business_id>/packages", views.PackagesView.as_view(), name="packages"),
    path(
        "businesses/<uuid:business_id>/packages/<uuid:package_id>",
        views.PackageDetailView.as_view(),
        name="package-detail",
    ),
    path(
        "businesses/<uuid:business_id>/packages/<uuid:package_id>/archive",
        views.PackageArchiveView.as_view(),
        name="package-archive",
    ),
]
