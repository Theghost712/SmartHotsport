import uuid

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import CursorPagination
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id",
            "created_at",
            "action",
            "actor",
            "business",
            "object_type",
            "object_id",
            "ip_address",
            "request_id",
            "details",
        ]
        read_only_fields = fields


class NewestFirst(CursorPagination):
    ordering = "-created_at"
    page_size = 50
    max_page_size = 200
    page_size_query_param = "limit"


class AuditLogListView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: AuditLogSerializer(many=True)})
    def get(self, request):
        queryset = AuditLog.objects.all()
        if business_id := request.query_params.get("business_id"):
            try:
                queryset = queryset.filter(business_id=uuid.UUID(business_id))
            except ValueError as exc:
                raise ValidationError({"business_id": ["Must be a UUID."]}) from exc
        if action := request.query_params.get("action"):
            queryset = queryset.filter(action=action)
        paginator = NewestFirst()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AuditLogSerializer(page, many=True).data)
