from rest_framework import serializers

from .models import Radacct


class SessionSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="radacctid")
    voucher_code = serializers.CharField(source="username")
    started_at = serializers.DateTimeField(source="acctstarttime")
    updated_at = serializers.DateTimeField(source="acctupdatetime")
    stopped_at = serializers.DateTimeField(source="acctstoptime")
    seconds = serializers.IntegerField(source="acctsessiontime")
    bytes_in = serializers.IntegerField(source="acctinputoctets")
    bytes_out = serializers.IntegerField(source="acctoutputoctets")
    mac_address = serializers.CharField(source="callingstationid")
    ip_address = serializers.CharField(source="framedipaddress", allow_null=True)
    terminate_cause = serializers.CharField(source="acctterminatecause", allow_null=True)
    device_name = serializers.SerializerMethodField()
    location_name = serializers.SerializerMethodField()

    class Meta:
        model = Radacct
        fields = [
            "id",
            "voucher_code",
            "voucher_id",
            "device_id",
            "device_name",
            "location_name",
            "started_at",
            "updated_at",
            "stopped_at",
            "seconds",
            "bytes_in",
            "bytes_out",
            "mac_address",
            "ip_address",
            "terminate_cause",
        ]

    def _device(self, obj):
        return self.context.get("devices", {}).get(obj.device_id)

    def get_device_name(self, obj) -> str | None:
        device = self._device(obj)
        return device.name if device else None

    def get_location_name(self, obj) -> str | None:
        device = self._device(obj)
        return device.location.name if device else None
