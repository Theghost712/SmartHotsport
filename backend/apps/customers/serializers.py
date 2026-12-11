from rest_framework import serializers

from apps.core.phone import mask_phone

from .models import BlockedDevice, Customer


class CustomerSerializer(serializers.ModelSerializer):
    phone = serializers.SerializerMethodField()
    purchases = serializers.IntegerField(read_only=True, default=0)
    spent_tzs = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Customer
        fields = [
            "id",
            "phone",
            "blocked_at",
            "block_reason",
            "data_deleted_at",
            "last_purchase_at",
            "purchases",
            "spent_tzs",
            "created_at",
        ]

    def get_phone(self, obj) -> str | None:
        # Owners and managers see the full number only in an export (FR-170).
        return mask_phone(obj.phone) if obj.phone else None


class BlockSerializer(serializers.Serializer):
    blocked = serializers.BooleanField(default=True)
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class BlockedDeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = BlockedDevice
        fields = ["id", "mac", "reason", "created_at"]


class DeviceBlockSerializer(serializers.Serializer):
    mac = serializers.CharField(max_length=32)
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
