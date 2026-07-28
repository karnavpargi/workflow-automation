"""Serializers for the platform integrations REST API."""

from rest_framework import serializers


class PlatformListSerializer(serializers.Serializer):
    """Read-only output serializer for platform list entries.

    Returns each platform's slug, display name, category, and the
    tenant-specific enabled status.
    """

    slug = serializers.CharField(read_only=True)
    display_name = serializers.CharField(read_only=True)
    category = serializers.CharField(read_only=True)
    enabled = serializers.BooleanField(read_only=True)


class PlatformToggleSerializer(serializers.Serializer):
    """Input serializer for a single platform toggle operation.

    Validates that the slug conforms to the expected format and that
    the enabled field is a boolean.
    """

    slug = serializers.SlugField(max_length=50)
    enabled = serializers.BooleanField()


class BulkToggleSerializer(serializers.Serializer):
    """Input serializer for bulk platform toggle operations.

    Accepts a list of platform toggle entries and validates that the
    batch contains between 1 and 12 items (inclusive).
    """

    platforms = PlatformToggleSerializer(many=True)

    def validate_platforms(self, value):
        """Validate the platforms list size constraints.

        Args:
            value: The deserialized list of platform toggle entries.

        Returns:
            The validated list of platform toggle entries.

        Raises:
            serializers.ValidationError: If the list is empty or exceeds
                12 items.
        """
        if len(value) > 12:
            raise serializers.ValidationError("Bulk update limited to 12 platforms")
        if len(value) < 1:
            raise serializers.ValidationError("At least one platform required")
        return value
