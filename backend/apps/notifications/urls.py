from django.urls import path

from . import views

urlpatterns = [
    path("businesses/<uuid:business_id>/notices", views.NoticesView.as_view(), name="notices"),
    path(
        "businesses/<uuid:business_id>/notices/read",
        views.NoticesReadView.as_view(),
        name="notices-read",
    ),
]
