from django.urls import path

from . import admin_views

urlpatterns = [
    path("users", admin_views.AdminUsersView.as_view(), name="admin-users"),
    path(
        "users/<uuid:user_id>/<slug:action>",
        admin_views.AdminUserStatusView.as_view(),
        name="admin-user-status",
    ),
]
