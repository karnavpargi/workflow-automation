"""DRF views for platform integration management.

Thin HTTP wrappers over the platform_services module. All business
logic (constraint enforcement, audit, events) lives in the service
layer; this module handles request parsing, serialization, and HTTP
status code mapping.
"""

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ViewSet

from integrations.platform_services import (
    BulkSizeExceeded,
    MinimumPlatformConstraintViolation,
    PlatformNotFound,
    bulk_toggle_platforms,
    list_platforms,
    toggle_platform,
)
from integrations.serializers import (
    BulkToggleSerializer,
    PlatformListSerializer,
    PlatformToggleSerializer,
)
from users.permissions import IsTenantAdmin


class PlatformToggleViewSet(ViewSet):
    """Manage per-tenant platform availability toggles.

    Provides list, single toggle, and bulk toggle endpoints for
    tenant administrators. All actions require the ``IsTenantAdmin``
    permission.
    """

    permission_classes = [IsTenantAdmin]

    def list(self, request):
        """Return all platforms with per-tenant enabled status.

        Args:
            request: DRF request with ``tenant`` set by TenantMiddleware.

        Returns:
            200 response with a list of platform dicts containing slug,
            display_name, category, and enabled fields.
        """
        platforms = list_platforms(request.tenant)
        serializer = PlatformListSerializer(platforms, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def partial_update(self, request, slug=None):
        """Toggle a single platform's enabled state.

        The platform slug comes from the URL path. The request body
        must contain an ``enabled`` boolean field.

        Args:
            request: DRF request with ``tenant`` and ``user``.
            slug: Platform slug from the URL path.

        Returns:
            200 with updated slug and enabled state on success.
            404 if the slug does not exist in the registry.
            409 if disabling would violate the minimum-platform constraint.
        """
        # Validate input: we only need the 'enabled' field from the body.
        # Build data dict with slug from URL for full serializer validation.
        data = {"slug": slug, "enabled": request.data.get("enabled")}
        serializer = PlatformToggleSerializer(data=data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = toggle_platform(
                tenant=request.tenant,
                slug=slug,
                enabled=serializer.validated_data["enabled"],
                actor=request.user,
            )
        except PlatformNotFound:
            return Response(
                {"detail": f"Platform '{slug}' not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except MinimumPlatformConstraintViolation as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["patch"], url_path="bulk")
    def bulk_update(self, request):
        """Apply a batch of platform toggle changes atomically.

        Accepts a list of up to 12 platform slug/enabled pairs. All
        changes are applied in a single transaction; if the resulting
        state would violate the minimum-platform constraint, the entire
        batch is rejected.

        Args:
            request: DRF request with ``tenant`` and ``user``.

        Returns:
            200 with a list of updated slug/enabled dicts on success.
            400 if validation fails or batch exceeds 12 items.
            409 if the batch would violate the minimum-platform constraint.
        """
        serializer = BulkToggleSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        changes = serializer.validated_data["platforms"]

        try:
            results = bulk_toggle_platforms(
                tenant=request.tenant,
                changes=changes,
                actor=request.user,
            )
        except BulkSizeExceeded:
            return Response(
                {"detail": "Bulk update limited to 12 platforms"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except PlatformNotFound as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND,
            )
        except MinimumPlatformConstraintViolation as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(results, status=status.HTTP_200_OK)
