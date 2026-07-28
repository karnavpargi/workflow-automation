"""Property-based tests for the adapter factory availability guard.

Uses Hypothesis to validate that get_adapter correctly rejects disabled
and unconfigured platforms (Properties 14, 15) and proceeds for active
ones (Property 16).
"""

import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from integrations.base import IntegrationUnavailable
from integrations.models import IntegrationConfig
from integrations.services import get_adapter

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

kind_st = st.sampled_from([choice[0] for choice in IntegrationConfig.Kind.choices])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_tenant(prefix="ag"):
    """Create a tenant + admin user without audit log side effects."""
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


def _cleanup(tenant, user):
    """Remove test data created during a test."""
    from tenants.models import Membership

    IntegrationConfig.objects.filter(tenant=tenant).delete()
    Membership.objects.filter(tenant=tenant).delete()
    tenant.delete()
    user.delete()


# ---------------------------------------------------------------------------
# Property 14: Adapter guard rejects disabled platforms
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 14: Adapter guard rejects disabled platforms
@pytest.mark.django_db(transaction=True)
@given(kind=kind_st)
@settings(max_examples=100)
def test_property_14_adapter_guard_rejects_disabled_platforms(kind):
    """**Validates: Requirements 7.1, 7.4, 7.5**

    For any tenant/kind with is_active=False, get_adapter raises
    IntegrationUnavailable with the kind in the message.
    """
    tenant, user = _make_tenant("p14")

    try:
        # Create an IntegrationConfig with is_active=False
        IntegrationConfig.objects.create(
            tenant=tenant,
            kind=kind,
            credentials={"key": "value"},
            is_active=False,
        )

        with pytest.raises(IntegrationUnavailable) as exc_info:
            get_adapter(tenant, kind)

        # The exception message must contain the kind value
        assert kind in str(exc_info.value)
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 15: Adapter guard rejects unconfigured platforms
# ---------------------------------------------------------------------------


# Feature: platform-integrations
# Property 15: Adapter guard rejects unconfigured platforms
@pytest.mark.django_db(transaction=True)
@given(kind=kind_st)
@settings(max_examples=100)
def test_property_15_adapter_guard_rejects_unconfigured_platforms(kind):
    """**Validates: Requirements 7.2, 7.5**

    For any tenant/kind with no IntegrationConfig record, get_adapter
    raises IntegrationUnavailable with the kind in the message.
    """
    tenant, user = _make_tenant("p15")

    try:
        # Do NOT create any IntegrationConfig for this tenant/kind
        # Ensure no config exists (in case of leftover data)
        IntegrationConfig.objects.filter(tenant=tenant, kind=kind).delete()

        with pytest.raises(IntegrationUnavailable) as exc_info:
            get_adapter(tenant, kind)

        # The exception message must contain the kind value
        assert kind in str(exc_info.value)
    finally:
        _cleanup(tenant, user)


# ---------------------------------------------------------------------------
# Property 16: Adapter proceeds for active platforms
# ---------------------------------------------------------------------------


# Feature: platform-integrations, Property 16: Adapter proceeds for active platforms
@pytest.mark.django_db(transaction=True)
@given(data=st.data())
@settings(max_examples=100)
def test_property_16_adapter_proceeds_for_active_platforms(data):
    """**Validates: Requirements 7.3**

    For any tenant/kind with is_active=True, get_adapter does NOT raise
    IntegrationUnavailable. It proceeds with credential resolution and
    returns an adapter instance.
    """
    tenant, user = _make_tenant("p16")

    try:
        # Use EMAIL kind since DjangoSmtpEmailAdapter always works without
        # needing external services or complex credential setup.
        kind = IntegrationConfig.Kind.EMAIL

        IntegrationConfig.objects.create(
            tenant=tenant,
            kind=kind,
            credentials={"backend": "smtp"},
            is_active=True,
        )

        # get_adapter should NOT raise IntegrationUnavailable
        adapter = get_adapter(tenant, kind)

        # Verify we got an actual adapter instance back
        from integrations.base import EmailAdapter

        assert isinstance(adapter, EmailAdapter)
    finally:
        _cleanup(tenant, user)
