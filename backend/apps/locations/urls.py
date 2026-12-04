from django.urls import path

from . import views

urlpatterns = [
    path(
        "businesses/<uuid:business_id>/locations",
        views.LocationsView.as_view(),
        name="locations",
    ),
    path(
        "businesses/<uuid:business_id>/locations/<uuid:location_id>",
        views.LocationDetailView.as_view(),
        name="location-detail",
    ),
]
