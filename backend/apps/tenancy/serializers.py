from rest_framework import serializers

from apps.accounts.serializers import UserSerializer

from .models import Business, BusinessMember


class BusinessSerializer(serializers.ModelSerializer):
    class Meta:
        model = Business
        fields = [
            "id",
            "name",
            "slug",
            "status",
            "status_reason",
            "phone",
            "email",
            "tcra_licence_no",
            "tcra_licence_type",
            "tcra_licence_expiry",
            "portal_color",
            "logo_updated_at",
            "approved_at",
            "created_at",
        ]
        read_only_fields = fields


class MyBusinessSerializer(BusinessSerializer):
    role = serializers.CharField(read_only=True)

    class Meta(BusinessSerializer.Meta):
        fields = [*BusinessSerializer.Meta.fields, "role"]
        read_only_fields = fields


class BusinessRegisterSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    phone = serializers.CharField(max_length=32, required=False)
    email = serializers.EmailField(required=False, allow_blank=True)
    tcra_licence_no = serializers.CharField(max_length=64, required=False, allow_blank=True)
    tcra_licence_type = serializers.CharField(max_length=64, required=False, allow_blank=True)
    tcra_licence_expiry = serializers.DateField(required=False, allow_null=True)
    portal_color = serializers.RegexField(r"^#[0-9A-Fa-f]{6}$", required=False)
    accept_dpa = serializers.BooleanField()


class BusinessUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    phone = serializers.CharField(max_length=32, required=False)
    email = serializers.EmailField(required=False, allow_blank=True)
    tcra_licence_no = serializers.CharField(max_length=64, required=False, allow_blank=True)
    tcra_licence_type = serializers.CharField(max_length=64, required=False, allow_blank=True)
    tcra_licence_expiry = serializers.DateField(required=False, allow_null=True)


class MemberSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = BusinessMember
        fields = ["id", "user", "role", "created_at"]
        read_only_fields = fields


class MemberCreateSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)
    role = serializers.ChoiceField(choices=BusinessMember.Role.choices)


class MemberUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=BusinessMember.Role.choices)


class StatusChangeSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True)
