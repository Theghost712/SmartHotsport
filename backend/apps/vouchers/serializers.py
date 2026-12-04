from rest_framework import serializers

from .models import Voucher, VoucherBatch, VoucherEvent


class VoucherSerializer(serializers.ModelSerializer):
    package_id = serializers.UUIDField(read_only=True)
    batch_id = serializers.UUIDField(read_only=True, allow_null=True)
    package_name = serializers.CharField(source="terms.package_name", read_only=True)
    price_tzs = serializers.IntegerField(source="terms.price_tzs", read_only=True)

    class Meta:
        model = Voucher
        fields = [
            "id",
            "code",
            "status",
            "channel",
            "package_id",
            "package_name",
            "price_tzs",
            "batch_id",
            "sold_at",
            "first_login_at",
            "expires_at",
            "activation_deadline_at",
            "used_seconds",
            "used_bytes",
            "created_at",
        ]


class VoucherEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = VoucherEvent
        fields = ["from_status", "to_status", "reason", "actor_id", "created_at"]


class VoucherDetailSerializer(VoucherSerializer):
    terms = serializers.JSONField()
    events = VoucherEventSerializer(many=True)
    seconds_left = serializers.IntegerField(allow_null=True)
    bytes_left = serializers.IntegerField(allow_null=True)

    class Meta(VoucherSerializer.Meta):
        fields = [*VoucherSerializer.Meta.fields, "terms", "events", "seconds_left", "bytes_left"]


class VoucherCreateSerializer(serializers.Serializer):
    package_id = serializers.UUIDField()


class SuspendSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class BatchSerializer(serializers.ModelSerializer):
    package_id = serializers.UUIDField(read_only=True)
    package_name = serializers.CharField(source="package.name", read_only=True)

    class Meta:
        model = VoucherBatch
        fields = ["id", "package_id", "package_name", "quantity", "note", "created_at"]


class BatchCreateSerializer(serializers.Serializer):
    package_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1, max_value=5000)
    note = serializers.CharField(max_length=120, required=False, allow_blank=True)
