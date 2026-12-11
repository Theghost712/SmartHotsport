from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import CursorPagination
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.core.exceptions import ServiceError

from . import services
from .access import ALL_ROLES, BusinessScopedAPIView, Role
from .models import Business, BusinessMember
from .serializers import (
    BusinessRegisterSerializer,
    BusinessSerializer,
    BusinessUpdateSerializer,
    MemberCreateSerializer,
    MemberSerializer,
    MemberUpdateSerializer,
    MyBusinessSerializer,
    StatusChangeSerializer,
)

OWNER = frozenset({Role.OWNER})
OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})


class MyBusinessesView(APIView):
    """Businesses the signed-in user belongs to, and registration of a new one."""

    @extend_schema(responses={200: MyBusinessSerializer(many=True)})
    def get(self, request):
        # Deliberately across tenants, but only the caller's own memberships.
        memberships = (
            BusinessMember.all_objects.filter(user=request.user)
            .select_related("business")
            .order_by("business__name")
        )
        rows = []
        for membership in memberships:
            business = membership.business
            business.role = membership.role
            rows.append(business)
        return Response(MyBusinessSerializer(rows, many=True).data)

    @extend_schema(request=BusinessRegisterSerializer, responses={201: MyBusinessSerializer})
    def post(self, request):
        data = BusinessRegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        business = services.register_business(
            user=request.user, data=data.validated_data, request=request
        )
        business.role = Role.OWNER
        return Response(MyBusinessSerializer(business).data, status=status.HTTP_201_CREATED)


class BusinessDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES, "PATCH": OWNER}
    writable_while_pending = True

    @extend_schema(responses={200: BusinessSerializer})
    def get(self, request, business_id):
        return Response(BusinessSerializer(self.business).data)

    @extend_schema(request=BusinessUpdateSerializer, responses={200: BusinessSerializer})
    def patch(self, request, business_id):
        data = BusinessUpdateSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        business = services.update_business(
            actor=request.user, business=self.business, data=data.validated_data, request=request
        )
        return Response(BusinessSerializer(business).data)


class MembersView(BusinessScopedAPIView):
    allowed_roles = {"GET": OWNER_MANAGER, "POST": OWNER}
    writable_while_pending = True

    @extend_schema(responses={200: MemberSerializer(many=True)})
    def get(self, request, business_id):
        members = (
            BusinessMember.objects.for_business(self.business)
            .select_related("user")
            .order_by("created_at")
        )
        return Response(MemberSerializer(members, many=True).data)

    @extend_schema(request=MemberCreateSerializer, responses={201: MemberSerializer})
    def post(self, request, business_id):
        data = MemberCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        member = services.add_member(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(MemberSerializer(member).data, status=status.HTTP_201_CREATED)


class MemberDetailView(BusinessScopedAPIView):
    allowed_roles = {"PATCH": OWNER, "DELETE": OWNER}
    writable_while_pending = True

    @extend_schema(request=MemberUpdateSerializer, responses={200: MemberSerializer})
    def patch(self, request, business_id, member_id):
        data = MemberUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        member = services.change_member_role(
            actor=request.user,
            business=self.business,
            member_id=member_id,
            role=data.validated_data["role"],
            request=request,
        )
        return Response(MemberSerializer(member).data)

    @extend_schema(responses={204: None})
    def delete(self, request, business_id, member_id):
        services.remove_member(
            actor=request.user, business=self.business, member_id=member_id, request=request
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Platform admin ----------------------------------------------------------------


class NewestFirst(CursorPagination):
    ordering = "-created_at"
    page_size = 50
    max_page_size = 100
    page_size_query_param = "limit"


class AdminBusinessListView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: BusinessSerializer(many=True)})
    def get(self, request):
        queryset = Business.objects.all()
        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        paginator = NewestFirst()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(BusinessSerializer(page, many=True).data)


class AdminBusinessStatusView(APIView):
    """POST /admin/businesses/{id}/{approve|suspend|reactivate|deactivate}."""

    permission_classes = [IsSuperAdmin]
    actions = {"approve", "suspend", "reactivate", "deactivate"}

    @extend_schema(request=StatusChangeSerializer, responses={200: BusinessSerializer})
    def post(self, request, business_id, action):
        if action not in self.actions:
            raise NotFound("Unknown action.")
        data = StatusChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        reason = data.validated_data.get("reason", "")
        if action in {"suspend", "deactivate"} and not reason:
            raise ServiceError("reason_required", "Give a reason for this change.")
        business = services.change_status(
            actor=request.user,
            business_id=business_id,
            action=action,
            reason=reason,
            request=request,
        )
        return Response(BusinessSerializer(business).data)


class BusinessLogoView(BusinessScopedAPIView):
    """Upload or remove the portal logo (FR-069). Owner only."""

    parser_classes = [MultiPartParser]
    allowed_roles = {"GET": ALL_ROLES, "PUT": OWNER, "DELETE": OWNER}
    writable_while_pending = True

    @extend_schema(responses={200: None})
    def get(self, request, business_id):
        from django.http import HttpResponse

        if not self.business.logo_png:
            raise ServiceError("not_found", "No logo yet.", status_code=404)
        return HttpResponse(bytes(self.business.logo_png), content_type="image/png")

    @extend_schema(
        request={
            "multipart/form-data": {
                "type": "object",
                "properties": {"logo": {"type": "string", "format": "binary"}},
            }
        },
        responses={204: None},
    )
    def put(self, request, business_id):
        from .logo import set_logo

        set_logo(
            actor=request.user,
            business=self.business,
            upload=request.FILES.get("logo"),
            request=request,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses={204: None})
    def delete(self, request, business_id):
        from .logo import remove_logo

        remove_logo(actor=request.user, business=self.business, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)
