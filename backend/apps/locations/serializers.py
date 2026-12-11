from rest_framework import serializers

from .models import Location


class LocationSerializer(serializers.ModelSerializer):
    portal_url = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = [
            "id",
            "name",
            "address",
            "description",
            "status",
            "portal_url",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_portal_url(self, obj) -> str:
        """The Wi-Fi page customers see at this location, so the owner can check it."""
        from apps.portal.services import portal_url

        return portal_url(obj)


class LocationWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Location
        fields = ["name", "address", "description", "status"]
        extra_kwargs = {"description": {"required": False}, "status": {"required": False}}
        validators = []  # uniqueness is reported by the service as location_name_taken
