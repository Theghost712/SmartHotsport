"""In-app notices for a business's dashboard (FR-123)."""

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from apps.tenancy.access import BusinessScopedAPIView, Role

from .models import Notice

READERS = frozenset({Role.OWNER, Role.MANAGER, Role.VIEWER})


class NoticeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notice
        fields = ["id", "level", "code", "text", "link", "created_at", "read_at"]


class NoticesView(BusinessScopedAPIView):
    allowed_roles = {"GET": READERS}

    @extend_schema(responses={200: dict})
    def get(self, request, business_id):
        rows = Notice.objects.filter(business=self.business)
        return Response(
            {
                "unread": rows.filter(read_at__isnull=True).count(),
                "notices": NoticeSerializer(rows[:30], many=True).data,
            }
        )


class NoticesReadView(BusinessScopedAPIView):
    allowed_roles = {"POST": READERS}
    writable_while_pending = True

    @extend_schema(request=None, responses={200: dict})
    def post(self, request, business_id):
        marked = Notice.objects.filter(business=self.business, read_at__isnull=True).update(
            read_at=timezone.now()
        )
        return Response({"marked": marked})
