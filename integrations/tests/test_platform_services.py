"""Property-based tests for platform integration services.

Uses Hypothesis to validate correctness properties across a wide range of
generated inputs. Each test references the specific design property it
validates.

Tests Properties 2, 4, 5, 6, 7, 8, 9, 10 (service layer core logic) and
Properties 11, 12, 13 (audit log and workflow event emission).
"""

import uuid
from unittest.mock import patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from integrations.models import PlatformRegistry, PlatformToggle
from integrations.platform_services import (
    MinimumPlatformConstraintViolation,
    PlatformNotFound,
    bulk_toggle_platforms,
    initialize_toggles_for_tenant,
    list_platforms,
    toggle_platform,
)

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

slug_st = st.from_regex(r"^[a-z0-9-]+$", fullmatch=True).filter(
    lambda s: 1 <= len(s) <= 50
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_tenant(prefix="t"):
    """Create a tenant + admin user without audit log side effects.

    Uses direct model creation to bypass the audit log entry that
    create_tenant normally emits (avoiding the append-only trigger).
    """
    from tenants.models import Membership, Tenant
    from users.models import User

    uid = uuid.uuid4().hex[:8]
    user = User.objects.create_user(
        email=f"{prefix}-{uid}@test.io",
        password="testpass",
        username=f"{prefix}-{uid}",
    )
    tenant = Tenant.objects.create(name=f"{prefix}-{uid}", slug=f"{prefix}-{uid}")
    Membership.objects.create(tenant=tenant, user=user, role=Membership.Role.ADMIN)
    return tenant, user


def _cleanup(tenant, user, extra_platforms=None):
    """Remove test data created during a test."""
    from tenants.models import Membership

    PlatformToggle.objects.filter(tenant=tenant).delete()
    Membership.objects.filter(tenant=tenant).delete()
    tenant.delete()
    user.delete()
    if extra_platforms:
        for p in extra_platforms:
            p.delete()


# ---------------------------------------------------------------------------
# Property 2: New registry entries default to disabled
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 2: New registry entries default to disabled
@pytest.mark.django_db(transaction=True)
@given(new_slug=slug_st)
@settings(max_examples=100)
def test_property_2_new_registry_entries_default_to_disabled(new_slug):
    """**Validates: Requirements 1.3**

    For any tenant and any platform added to PlatformRegistry,
    list_platforms returns it with enabled=False when no toggle exists.
    """
    # Skip if slug collides with existing entries
    if PlatformRegistry.objects.filter(slug=new_slug).exists():
        return

    tenant, user = _make_tenant("p2")
    entry = PlatformRegistry.objects.create(
        slug=new_slug, display_name=f"Test {new_slug}", category="crm"
    )

    try:
        platforms = list_platforms(tenant)
        match = [p for p in platforms if p["slug"] == new_slug]
        assert len(match) == 1
        assert match[0]["enabled"] is False
    finally:
        _cleanup(tenant, user, extra_platforms=[entry])


# ---------------------------------------------------------------------------
# Property 4: Toggle correctness
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 4: Toggle correctness
@pytest.mark.django_db(transaction=True)
@given(target_state=st.booleans())
@settings(max_examples=100)
def test_property_4_toggle_correctness(target_state):
    """**Validates: Requirements 2.1, 2.2**

    For any valid tenant/slug/state, toggle_platform results in correct
    state (when constraint isn't violated).
    """
    tenant, user = _make_tenant("p4")

    try:
        # Get registry platforms and ensure at least 2 are enabled
        registry_entries = list(PlatformRegistry.objects.all()[:3])
        if len(registry_entries) < 2:
            return

        # Enable at least 2 platforms so we can safely toggle any one
        for entry in registry_entries[:2]:
            PlatformToggle.objects.update_or_create(
                tenant=tenant,
                platform=entry,
                defaults={"enabled": True},
            )

        # Pick the first platform to test the toggle
        test_platform = registry_entries[0]

        with patch("audit.services.log"), patch("workflows.services.emit_event"):
            result = toggle_platform(tenant, test_platform.slug, target_state, user)

        assert result["slug"] == test_platform.slug
        assert result["enabled"] == target_state

        # Verify persisted state matches
        toggle = PlatformToggle.objects.get(tenant=tenant, platform=test_platform)
        assert toggle.enabled == target_state
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 5: Invalid slug toggle rejection
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 5: Invalid slug toggle rejection
@pytest.mark.django_db(transaction=True)
@given(bad_slug=slug_st, enabled=st.booleans())
@settings(max_examples=100)
def test_property_5_invalid_slug_toggle_rejection(bad_slug, enabled):
    """**Validates: Requirements 2.3**

    For any non-existent slug, toggle_platform raises PlatformNotFound.
    """
    # Skip if the slug happens to exist in the registry
    if PlatformRegistry.objects.filter(slug=bad_slug).exists():
        return

    tenant, user = _make_tenant("p5")

    try:
        with pytest.raises(PlatformNotFound):
            toggle_platform(tenant, bad_slug, enabled, user)
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 6: Toggle idempotence
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 6: Toggle idempotence
@pytest.mark.django_db(transaction=True)
@given(initial_state=st.booleans())
@settings(max_examples=100)
def test_property_6_toggle_idempotence(initial_state):
    """**Validates: Requirements 2.4**

    Toggling to current state is a no-op (no updated_at change).
    """
    tenant, user = _make_tenant("p6")

    try:
        registry_entries = list(PlatformRegistry.objects.all()[:3])
        if len(registry_entries) < 2:
            return

        # Enable at least 2 platforms to avoid constraint issues
        for entry in registry_entries[:2]:
            PlatformToggle.objects.update_or_create(
                tenant=tenant,
                platform=entry,
                defaults={"enabled": True},
            )

        test_platform = registry_entries[0]

        # Set to the initial state first
        with patch("audit.services.log"), patch("workflows.services.emit_event"):
            toggle_platform(tenant, test_platform.slug, initial_state, user)

        # Record the updated_at timestamp
        toggle = PlatformToggle.objects.get(tenant=tenant, platform=test_platform)
        original_updated_at = toggle.updated_at

        # Toggle again to the SAME state (should be a no-op)
        with (
            patch("audit.services.log") as mock_audit2,
            patch("workflows.services.emit_event") as mock_event2,
        ):
            result = toggle_platform(tenant, test_platform.slug, initial_state, user)

        assert result["enabled"] == initial_state

        # Verify no audit or event calls for idempotent operation
        mock_audit2.assert_not_called()
        mock_event2.assert_not_called()

        # Verify updated_at has NOT changed
        toggle.refresh_from_db()
        assert toggle.updated_at == original_updated_at
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 7: Tenant initialization completeness
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 7: Tenant initialization completeness
@pytest.mark.django_db(transaction=True)
@given(data=st.data())
@settings(max_examples=100)
def test_property_7_tenant_initialization_completeness(data):
    """**Validates: Requirements 2.6**

    After initialize_toggles_for_tenant, exactly one toggle per registry
    entry exists, all disabled.
    """
    tenant, user = _make_tenant("p7")

    try:
        # Call initialize explicitly
        initialize_toggles_for_tenant(tenant)

        registry_count = PlatformRegistry.objects.count()
        toggle_count = PlatformToggle.objects.filter(tenant=tenant).count()

        assert toggle_count == registry_count

        # All toggles should be disabled
        enabled_count = PlatformToggle.objects.filter(
            tenant=tenant, enabled=True
        ).count()
        assert enabled_count == 0
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 8: Minimum platform constraint enforcement
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 8: Minimum platform constraint enforcement
@pytest.mark.django_db(transaction=True)
@given(data=st.data())
@settings(max_examples=100)
def test_property_8_minimum_platform_constraint_enforcement(data):
    """**Validates: Requirements 3.1, 3.2**

    Can't disable the last enabled platform.
    """
    tenant, user = _make_tenant("p8")

    try:
        registry_entries = list(PlatformRegistry.objects.all())
        if not registry_entries:
            return

        # Pick a random platform to be the sole enabled one
        sole_entry = data.draw(st.sampled_from(registry_entries), label="platform")

        # Ensure all toggles exist and are disabled
        initialize_toggles_for_tenant(tenant)
        PlatformToggle.objects.filter(tenant=tenant).update(enabled=False)

        # Enable exactly one
        PlatformToggle.objects.filter(tenant=tenant, platform=sole_entry).update(
            enabled=True
        )

        # Trying to disable the only enabled platform must raise
        with pytest.raises(MinimumPlatformConstraintViolation):
            toggle_platform(tenant, sole_entry.slug, False, user)

        # Verify state unchanged
        toggle = PlatformToggle.objects.get(tenant=tenant, platform=sole_entry)
        assert toggle.enabled is True
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 9: Bulk constraint and atomicity
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 9: Bulk constraint and atomicity
@pytest.mark.django_db(transaction=True)
@given(data=st.data())
@settings(max_examples=100)
def test_property_9_bulk_constraint_and_atomicity(data):
    """**Validates: Requirements 3.3, 3.4**

    Bulk operations that would leave 0 enabled are rejected atomically.
    """
    tenant, user = _make_tenant("p9")

    try:
        registry_entries = list(PlatformRegistry.objects.all()[:4])
        if len(registry_entries) < 2:
            return

        # Initialize toggles for the tenant
        initialize_toggles_for_tenant(tenant)

        # Enable a random subset (at least 1, at most all of the first 4)
        enabled_entries = data.draw(
            st.lists(
                st.sampled_from(registry_entries),
                min_size=1,
                max_size=len(registry_entries),
                unique=True,
            ),
            label="enabled_platforms",
        )

        # Set up: disable all, then enable the chosen subset
        PlatformToggle.objects.filter(tenant=tenant).update(enabled=False)
        for entry in enabled_entries:
            PlatformToggle.objects.filter(tenant=tenant, platform=entry).update(
                enabled=True
            )

        # Build a bulk request that disables ALL currently-enabled platforms
        changes = [{"slug": e.slug, "enabled": False} for e in enabled_entries]

        # Capture state before
        state_before = dict(
            PlatformToggle.objects.filter(tenant=tenant).values_list(
                "platform__slug", "enabled"
            )
        )

        with pytest.raises(MinimumPlatformConstraintViolation):
            bulk_toggle_platforms(tenant, changes, user)

        # Verify state is unchanged (atomicity)
        state_after = dict(
            PlatformToggle.objects.filter(tenant=tenant).values_list(
                "platform__slug", "enabled"
            )
        )
        assert state_before == state_after
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 10: List completeness
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 10: List completeness
@pytest.mark.django_db(transaction=True)
@given(data=st.data())
@settings(max_examples=100)
def test_property_10_list_completeness(data):
    """**Validates: Requirements 4.1**

    list_platforms returns exactly one entry per registry row.
    """
    tenant, user = _make_tenant("p10")

    try:
        # Optionally toggle some random platforms to various states
        registry_entries = list(PlatformRegistry.objects.all())
        if registry_entries:
            to_enable = data.draw(
                st.lists(
                    st.sampled_from(registry_entries),
                    max_size=min(5, len(registry_entries)),
                    unique=True,
                ),
                label="enabled_subset",
            )
            for entry in to_enable:
                PlatformToggle.objects.update_or_create(
                    tenant=tenant, platform=entry, defaults={"enabled": True}
                )

        platforms = list_platforms(tenant)
        registry_count = PlatformRegistry.objects.count()

        # Exactly one entry per registry row
        assert len(platforms) == registry_count

        # Every entry has required fields
        registry_slugs = set(PlatformRegistry.objects.values_list("slug", flat=True))
        returned_slugs = {p["slug"] for p in platforms}
        assert returned_slugs == registry_slugs

        # Each entry has the correct fields and types
        for p in platforms:
            assert "slug" in p
            assert "display_name" in p
            assert "category" in p
            assert "enabled" in p
            assert isinstance(p["enabled"], bool)
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 11: Audit entry on state transition
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 11: Audit entry on state transition
@pytest.mark.django_db(transaction=True)
@given(enabled=st.booleans())
@settings(max_examples=100)
def test_property_11_audit_entry_on_state_transition(enabled):
    """**Validates: Requirements 5.1, 5.2, 5.3**

    For any toggle that changes state, exactly one audit log entry is written
    with the correct event name.
    """
    tenant, user = _make_tenant("p11")
    uid = uuid.uuid4().hex[:8]
    platform, _ = PlatformRegistry.objects.get_or_create(
        slug=f"p11-plat-{uid}",
        defaults={"display_name": f"P11-{uid}", "category": "crm"},
    )
    other_platform, _ = PlatformRegistry.objects.get_or_create(
        slug=f"p11-other-{uid}",
        defaults={"display_name": f"P11Other-{uid}", "category": "email"},
    )

    try:
        # Set the platform to the OPPOSITE state so toggling causes a transition
        PlatformToggle.objects.update_or_create(
            tenant=tenant,
            platform=platform,
            defaults={"enabled": not enabled},
        )

        # If disabling, ensure another platform is enabled for the constraint
        if not enabled:
            PlatformToggle.objects.update_or_create(
                tenant=tenant,
                platform=other_platform,
                defaults={"enabled": True},
            )

        with (
            patch("audit.services.log") as mock_audit_log,
            patch("workflows.services.emit_event"),
        ):
            toggle_platform(
                tenant=tenant, slug=platform.slug, enabled=enabled, actor=user
            )

        expected_event = (
            "integration.platform.enabled"
            if enabled
            else "integration.platform.disabled"
        )
        mock_audit_log.assert_called_once()
        call_kwargs = mock_audit_log.call_args[1]
        assert call_kwargs["tenant"] == tenant
        assert call_kwargs["actor"] == user
        assert call_kwargs["event"] == expected_event
        assert call_kwargs["payload"] == {"slug": platform.slug}
    finally:
        _cleanup(tenant, user, extra_platforms=[platform, other_platform])


# ---------------------------------------------------------------------------
# Property 12: No side effects for idempotent operations
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 12: No side effects for idempotent operations
@pytest.mark.django_db(transaction=True)
@given(enabled=st.booleans())
@settings(max_examples=100)
def test_property_12_no_side_effects_for_idempotent_operations(enabled):
    """**Validates: Requirements 5.4, 6.4**

    When toggling to the current state, no audit log entry and no workflow event.
    """
    tenant, user = _make_tenant("p12")
    uid = uuid.uuid4().hex[:8]
    platform, _ = PlatformRegistry.objects.get_or_create(
        slug=f"p12-plat-{uid}",
        defaults={"display_name": f"P12-{uid}", "category": "crm"},
    )
    other_platform, _ = PlatformRegistry.objects.get_or_create(
        slug=f"p12-other-{uid}",
        defaults={"display_name": f"P12Other-{uid}", "category": "email"},
    )

    try:
        # Set the platform to the SAME state we will toggle to (idempotent)
        PlatformToggle.objects.update_or_create(
            tenant=tenant,
            platform=platform,
            defaults={"enabled": enabled},
        )

        # Ensure minimum constraint is satisfied
        PlatformToggle.objects.update_or_create(
            tenant=tenant,
            platform=other_platform,
            defaults={"enabled": True},
        )

        with (
            patch("audit.services.log") as mock_audit_log,
            patch("workflows.services.emit_event") as mock_emit_event,
        ):
            result = toggle_platform(
                tenant=tenant, slug=platform.slug, enabled=enabled, actor=user
            )

        mock_audit_log.assert_not_called()
        mock_emit_event.assert_not_called()
        assert result == {"slug": platform.slug, "enabled": enabled}
    finally:
        _cleanup(tenant, user, extra_platforms=[platform, other_platform])


# ---------------------------------------------------------------------------
# Property 13: Workflow event on state transition
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 13: Workflow event on state transition
@pytest.mark.django_db(transaction=True)
@given(enabled=st.booleans())
@settings(max_examples=100)
def test_property_13_workflow_event_on_state_transition(enabled):
    """**Validates: Requirements 6.1, 6.2**

    For any toggle that changes state, exactly one workflow event is emitted
    with the correct event name and payload containing tenant_id, slug, and
    ISO-8601 timestamp.
    """
    tenant, user = _make_tenant("p13")
    uid = uuid.uuid4().hex[:8]
    platform, _ = PlatformRegistry.objects.get_or_create(
        slug=f"p13-plat-{uid}",
        defaults={"display_name": f"P13-{uid}", "category": "crm"},
    )
    other_platform, _ = PlatformRegistry.objects.get_or_create(
        slug=f"p13-other-{uid}",
        defaults={"display_name": f"P13Other-{uid}", "category": "email"},
    )

    try:
        # Set the platform to the OPPOSITE state so toggling causes a transition
        PlatformToggle.objects.update_or_create(
            tenant=tenant,
            platform=platform,
            defaults={"enabled": not enabled},
        )

        # If disabling, ensure another platform is enabled
        if not enabled:
            PlatformToggle.objects.update_or_create(
                tenant=tenant,
                platform=other_platform,
                defaults={"enabled": True},
            )

        with (
            patch("audit.services.log"),
            patch("workflows.services.emit_event") as mock_emit_event,
        ):
            toggle_platform(
                tenant=tenant, slug=platform.slug, enabled=enabled, actor=user
            )

        expected_event = (
            "integration.platform.enabled"
            if enabled
            else "integration.platform.disabled"
        )
        mock_emit_event.assert_called_once()
        call_kwargs = mock_emit_event.call_args[1]
        assert call_kwargs["tenant"] == tenant
        assert call_kwargs["name"] == expected_event
        payload = call_kwargs["payload"]
        assert payload["tenant_id"] == tenant.pk
        assert payload["slug"] == platform.slug
        assert "timestamp" in payload
        # ISO-8601 format contains 'T' separator
        assert "T" in payload["timestamp"]
    finally:
        _cleanup(tenant, user, extra_platforms=[platform, other_platform])
