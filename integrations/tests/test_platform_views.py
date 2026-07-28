"""Unit tests for PlatformToggleViewSet.

Tests cover authentication, permissions, response shape, single and
bulk toggle operations, and error handling via the full HTTP
request/response cycle.

Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7
"""

from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from integrations.models import PlatformRegistry, PlatformToggle
from tenants.models import Membership, Tenant
from users.models import User

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def admin_client():
    """Authenticated admin client with tenant header set."""
    user = User.objects.create_user(email="admin@t.io", password="p", username="admin1")
    tenant = Tenant.objects.create(name="Test", slug="test-tenant")
    Membership.objects.create(tenant=tenant, user=user, role=Membership.Role.ADMIN)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_TENANT_SLUG="test-tenant")
    return client, tenant, user


@pytest.fixture
def member_client():
    """Authenticated member (non-admin) client with tenant header set."""
    user = User.objects.create_user(
        email="member@t.io", password="p", username="member1"
    )
    tenant = Tenant.objects.create(name="Test2", slug="test-tenant2")
    Membership.objects.create(tenant=tenant, user=user, role=Membership.Role.MEMBER)
    client = APIClient()
    client.force_authenticate(user=user)
    client.credentials(HTTP_X_TENANT_SLUG="test-tenant2")
    return client, tenant, user


@pytest.fixture
def platforms():
    """Ensure a small set of PlatformRegistry entries exist for testing.

    Uses get_or_create because seed migrations already insert the 12
    default platforms into the registry.
    """
    slugs = [
        ("hubspot", "HubSpot", "crm"),
        ("slack", "Slack", "chat"),
        ("notion", "Notion", "documentation"),
    ]
    result = []
    for slug, display_name, category in slugs:
        obj, _ = PlatformRegistry.objects.get_or_create(
            slug=slug,
            defaults={"display_name": display_name, "category": category},
        )
        result.append(obj)
    return result


# ---------------------------------------------------------------------------
# URL constants
# ---------------------------------------------------------------------------

LIST_URL = "/api/integrations/platforms/"
BULK_URL = "/api/integrations/platforms/bulk/"


def toggle_url(slug: str) -> str:
    """Return the single-toggle PATCH URL for the given slug."""
    return f"/api/integrations/platforms/{slug}/"


# ---------------------------------------------------------------------------
# Authentication & Permission Tests (Requirements 4.4, 4.5)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_list_401_unauthenticated():
    """Unauthenticated requests are rejected with 401."""
    client = APIClient()
    resp = client.get(LIST_URL)
    assert resp.status_code == 401


@pytest.mark.django_db
def test_patch_401_unauthenticated():
    """Unauthenticated PATCH requests are rejected with 401."""
    client = APIClient()
    resp = client.patch(toggle_url("hubspot"), {"enabled": True}, format="json")
    assert resp.status_code == 401


@pytest.mark.django_db
def test_list_403_non_admin(member_client, platforms):
    """Non-admin tenant members are rejected with 403."""
    client, _, _ = member_client
    resp = client.get(LIST_URL)
    assert resp.status_code == 403


@pytest.mark.django_db
def test_patch_403_non_admin(member_client, platforms):
    """Non-admin tenant members cannot toggle platforms."""
    client, _, _ = member_client
    resp = client.patch(toggle_url("hubspot"), {"enabled": True}, format="json")
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# List Endpoint Tests (Requirement 4.1)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@patch("workflows.services.emit_event")
@patch("audit.services.log")
def test_list_200_response_shape(mock_audit, mock_event, admin_client, platforms):
    """GET /api/integrations/platforms/ returns all platforms with correct shape."""
    client, _, _ = admin_client
    resp = client.get(LIST_URL)

    assert resp.status_code == 200
    data = resp.json()

    # Seed migration creates 12 platforms; at minimum those should be present
    assert len(data) >= 3

    # Verify response shape: each entry has the required fields
    for entry in data:
        assert "slug" in entry
        assert "display_name" in entry
        assert "category" in entry
        assert "enabled" in entry

    # Verify our fixture platforms are present
    slugs = {e["slug"] for e in data}
    assert {"hubspot", "slack", "notion"}.issubset(slugs)

    # Default state is disabled (no toggles created for this tenant)
    for entry in data:
        assert entry["enabled"] is False


# ---------------------------------------------------------------------------
# Single Toggle Tests (Requirements 4.2, 4.3)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@patch("workflows.services.emit_event")
@patch("audit.services.log")
def test_patch_200_valid_toggle(mock_audit, mock_event, admin_client, platforms):
    """PATCH with valid slug and enabled=True returns 200 with updated state."""
    client, _, _ = admin_client
    resp = client.patch(toggle_url("hubspot"), {"enabled": True}, format="json")

    assert resp.status_code == 200
    data = resp.json()
    assert data["slug"] == "hubspot"
    assert data["enabled"] is True


@pytest.mark.django_db
@patch("workflows.services.emit_event")
@patch("audit.services.log")
def test_patch_404_invalid_slug(mock_audit, mock_event, admin_client, platforms):
    """PATCH with a slug that doesn't exist returns 404."""
    client, _, _ = admin_client
    resp = client.patch(
        toggle_url("nonexistent-platform"), {"enabled": True}, format="json"
    )

    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


@pytest.mark.django_db
@patch("workflows.services.emit_event")
@patch("audit.services.log")
def test_patch_409_minimum_constraint_violated(
    mock_audit, mock_event, admin_client, platforms
):
    """PATCH disabling the only enabled platform returns 409."""
    client, tenant, _ = admin_client

    # Enable exactly one platform
    platform = PlatformRegistry.objects.get(slug="hubspot")
    PlatformToggle.objects.create(tenant=tenant, platform=platform, enabled=True)

    # Try to disable it — should fail with 409
    resp = client.patch(toggle_url("hubspot"), {"enabled": False}, format="json")

    assert resp.status_code == 409
    assert "at least one platform" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Bulk Toggle Tests (Requirements 4.6, 4.7)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@patch("workflows.services.emit_event")
@patch("audit.services.log")
def test_bulk_400_exceeds_12_items(mock_audit, mock_event, admin_client, platforms):
    """Bulk PATCH with more than 12 items returns 400."""
    client, _, _ = admin_client

    # Create 13 platform entries to submit
    payload = {
        "platforms": [{"slug": f"platform-{i}", "enabled": True} for i in range(13)]
    }
    resp = client.patch(BULK_URL, payload, format="json")

    assert resp.status_code == 400


@pytest.mark.django_db
@patch("workflows.services.emit_event")
@patch("audit.services.log")
def test_bulk_200_valid_batch(mock_audit, mock_event, admin_client, platforms):
    """Bulk PATCH with valid payload returns 200 with updated states."""
    client, _, _ = admin_client

    payload = {
        "platforms": [
            {"slug": "hubspot", "enabled": True},
            {"slug": "slack", "enabled": True},
        ]
    }
    resp = client.patch(BULK_URL, payload, format="json")

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert {"slug": "hubspot", "enabled": True} in data
    assert {"slug": "slack", "enabled": True} in data
