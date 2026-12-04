from rest_framework import serializers

from .models import User


class UserSerializer(serializers.ModelSerializer):
    phone_verified = serializers.SerializerMethodField()
    two_factor_enabled = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "phone",
            "email",
            "full_name",
            "platform_role",
            "phone_verified",
            "two_factor_enabled",
            "created_at",
        ]
        read_only_fields = fields

    def get_phone_verified(self, obj: User) -> bool:
        return obj.phone_verified_at is not None


class RegisterSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)
    password = serializers.CharField(write_only=True, max_length=128)
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)


class PhoneSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)


class VerifyPhoneSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)
    code = serializers.RegexField(r"^\d{6}$")


class LoginSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)
    password = serializers.CharField(write_only=True, max_length=128)
    totp_code = serializers.RegexField(r"^\d{6}$", required=False, allow_blank=True)


class PasswordResetConfirmSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)
    code = serializers.RegexField(r"^\d{6}$")
    new_password = serializers.CharField(write_only=True, max_length=128)


class TotpCodeSerializer(serializers.Serializer):
    code = serializers.RegexField(r"^\d{6}$")
