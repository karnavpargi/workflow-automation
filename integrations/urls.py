"""URL routes for the integrations app."""

from django.urls import path

from integrations.views import PlatformToggleViewSet

urlpatterns = [
    path(
        "platforms/",
        PlatformToggleViewSet.as_view({"get": "list"}),
        name="platform-list",
    ),
    path(
        "platforms/bulk/",
        PlatformToggleViewSet.as_view({"patch": "bulk_update"}),
        name="platform-bulk-update",
    ),
    path(
        "platforms/<slug:slug>/",
        PlatformToggleViewSet.as_view({"patch": "partial_update"}),
        name="platform-toggle",
    ),
]
