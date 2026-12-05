from django.urls import path

from . import views

urlpatterns = [
    path(
        "businesses/<uuid:business_id>/tickets", views.BusinessTicketsView.as_view(), name="tickets"
    ),
    path(
        "businesses/<uuid:business_id>/tickets/<uuid:ticket_id>",
        views.BusinessTicketDetailView.as_view(),
        name="ticket-detail",
    ),
    path("admin/tickets", views.AdminTicketsView.as_view(), name="admin-tickets"),
    path(
        "admin/tickets/<uuid:ticket_id>", views.AdminTicketDetailView.as_view(), name="admin-ticket"
    ),
    path(
        "admin/tickets/<uuid:ticket_id>/close",
        views.AdminTicketCloseView.as_view(),
        name="admin-ticket-close",
    ),
]
