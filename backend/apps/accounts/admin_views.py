"""Platform administration of user accounts: suspend and reactivate (FR-007)."""

from django.db.models import Count
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.core.pagination import paginate
from apps.core.phone import normalize_phone

from .models import User
from .permissions import IsSuperAdmin


class AdminUserSerializer(serializers.ModelSerializer):
    businesses = serializers.IntegerField(read_only=True, default=0)
    two_factor_enabled = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "phone",
            "email",
            "full_name",
            "platform_role",
            "is_active",
            "two_factor_enabled",
            "businesses",
            "created_at",
        ]


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class AdminUsersView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: AdminUserSerializer(many=True)})
    def get(self, request):
        rows = User.objects.annotate(businesses=Count("memberships")).select_related("totp_device")
        if phone := request.query_params.get("phone"):
            rows = rows.filter(phone=normalize_phone(phone))
        if request.query_params.get("suspended") in ("1", "true"):
            rows = rows.filter(is_active=False)
        return paginate(self, rows, AdminUserSerializer)


class AdminUserStatusView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(request=ReasonSerializer, responses={200: AdminUserSerializer})
    def post(self, request, user_id, action):
        if action not in ("suspend", "reactivate"):
            raise ServiceError("not_found", "Unknown action.", status_code=404)
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = User.objects.filter(pk=user_id).first()
        if user is None:
            raise ServiceError("not_found", "User not found.", status_code=404)
        suspend = action == "suspend"
        if suspend and user.pk == request.user.pk:
            raise ServiceError(
                "cannot_suspend_self", "You cannot suspend your own account.", status_code=409
            )
        if suspend and not data.validated_data["reason"]:
            raise ServiceError("reason_required", "Give a reason for the suspension.")
        if (
            suspend
            and user.is_super_admin
            and (User.objects.filter(platform_role=user.platform_role, is_active=True).count() <= 1)
        ):
            raise ServiceError(
                "last_super_admin",
                "The last active super admin cannot be suspended.",
                status_code=409,
            )
        # An inactive user can no longer sign in, and existing sessions stop at once:
        # Django's auth backend does not load inactive users.
        user.is_active = not suspend
        user.save(update_fields=["is_active", "updated_at"])
        audit.record(
            "user.suspended" if suspend else "user.reactivated",
            actor=request.user,
            obj=user,
            request=request,
            details={"reason": data.validated_data["reason"]},
        )
        return Response(AdminUserSerializer(user).data)
