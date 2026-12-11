"""Cursor pagination for list endpoints (SDD 8.1: ?cursor=&limit=, limit at most 100)."""

from rest_framework.pagination import CursorPagination


class CursorPage(CursorPagination):
    page_size = 50
    page_size_query_param = "limit"
    max_page_size = 100
    ordering = "-created_at"


def paginate(view, queryset, serializer_class, *, ordering="-created_at"):
    paginator = CursorPage()
    paginator.ordering = ordering
    page = paginator.paginate_queryset(queryset, view.request, view=view)
    return paginator.get_paginated_response(serializer_class(page, many=True).data)
