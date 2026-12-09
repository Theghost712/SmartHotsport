from rest_framework import serializers

from .drivers import get_driver
from .models import DeviceHealth, NetworkDevice


class DeviceSerializer(serializers.ModelSerializer):
    location_id = serializers.UUIDField(read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = NetworkDevice
        fields = [
            "id",
            "name",
            "vendor",
            "status",
            "location_id",
            "location_name",
            "tunnel_ip",
            "tunnel_ip_secondary",
            "routeros_version",
            "last_seen_at",
            "last_check_at",
            "missed_checks",
            "capabilities",
            "created_at",
        ]

    def get_capabilities(self, obj) -> list[str]:
        if obj.status == NetworkDevice.Status.REMOVED:
            return []
        return sorted(get_driver(obj).capabilities)


class DeviceCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    location_id = serializers.UUIDField()
    vendor = serializers.ChoiceField(
        choices=NetworkDevice.Vendor.choices, default=NetworkDevice.Vendor.MIKROTIK
    )


class OmadaSettingsSerializer(serializers.Serializer):
    """An Omada controller and its Hotspot Operator account (docs/adr/0003)."""

    controller_url = serializers.CharField(
        max_length=200, help_text="For example https://omada.example.com:8043"
    )
    controller_id = serializers.CharField(
        max_length=64, help_text="The ID in the controller's address after the host"
    )
    site = serializers.CharField(max_length=80, help_text="The site name, for example Default")
    username = serializers.CharField(max_length=80, help_text="Hotspot Operator user name")
    password = serializers.CharField(max_length=128, write_only=True)
    version = serializers.CharField(max_length=20, help_text="Controller version, e.g. 5.15.20")
    verify_tls = serializers.BooleanField(
        default=True, help_text="Turn off only for a controller with a self-signed certificate"
    )


class SetupScriptSerializer(serializers.Serializer):
    script = serializers.CharField()
    fetch_command = serializers.CharField()
    expires_at = serializers.DateTimeField()


class DeviceHealthSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceHealth
        fields = ["checked_at", "ok", "latency_ms", "active_sessions", "routeros_version", "error"]
