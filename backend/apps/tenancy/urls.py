from django.urls import path

from . import views

app_name = "tenancy"

urlpatterns = [
    path("businesses", views.MyBusinessesView.as_view(), name="my-businesses"),
    path(
        "businesses/<uuid:business_id>/",
        views.BusinessDetailView.as_view(),
        name="business-detail",
    ),
    path(
        "businesses/<uuid:business_id>/logo",
        views.BusinessLogoView.as_view(),
        name="business-logo",
    ),
    path(
        "businesses/<uuid:business_id>/members",
        views.MembersView.as_view(),
        name="members",
    ),
    path(
        "businesses/<uuid:business_id>/members/<uuid:member_id>",
        views.MemberDetailView.as_view(),
        name="member-detail",
    ),
    path("admin/businesses", views.AdminBusinessListView.as_view(), name="admin-businesses"),
    path(
        "admin/businesses/<uuid:business_id>/<slug:action>",
        views.AdminBusinessStatusView.as_view(),
        name="admin-business-status",
    ),
]
