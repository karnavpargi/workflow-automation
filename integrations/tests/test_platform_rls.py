"""Cross-tenant isolation contract for integrations_platformtoggle."""

from collections.abc import Generator

import pytest
from django.db import connection

from tenants.rls import enable_rls_on, reset_session_tenant, set_session_tenant

_RLS_TABLES = ("integrations_platformtoggle",)


@pytest.fixture(autouse=True)
def _restore_rls_state() -> Generator[None, None, None]:
    """Make sure RLS is off for the platform toggle table around this test."""
    with connection.cursor() as cur:
        for table in _RLS_TABLES:
            cur.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
            cur.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
    yield
    with connection.cursor() as cur:
        for table in _RLS_TABLES:
            cur.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
            cur.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")


@pytest.mark.django_db(transaction=True)
def test_rls_blocks_cross_tenant_platform_toggle_rows():
    """Setting a session tenant filters PlatformToggle rows to that tenant."""
    from integrations.models import PlatformRegistry, PlatformToggle
    from tenants.models import Tenant

    # Step 1: create two tenants (raw model creation to avoid audit log complexity)
    ta = Tenant.objects.create(name="A", slug="a")
    tb = Tenant.objects.create(name="B", slug="b")

    # Step 2: create a platform registry entry (seed data is not available in
    # transaction=True tests because the DB is truncated between tests)
    platform = PlatformRegistry.objects.create(
        slug="test-platform", display_name="Test Platform", category="crm"
    )

    # Step 3: create toggles for both tenants
    PlatformToggle.objects.create(tenant=ta, platform=platform, enabled=True)
    PlatformToggle.objects.create(tenant=tb, platform=platform, enabled=True)

    # Step 4: enable RLS so the policy applies to the SELECT
    enable_rls_on("integrations_platformtoggle")

    # Step 5: set session tenant and verify isolation
    try:
        set_session_tenant(ta.id)
        with connection.cursor() as cur:
            cur.execute("SELECT tenant_id FROM integrations_platformtoggle")
            rows = [r[0] for r in cur.fetchall()]

        # The RLS contract: only tenant A's rows are visible
        assert rows, "expected at least one platform toggle row for tenant A"
        assert all(r == ta.id for r in rows), f"leaked rows: {rows}"
        assert ta.id != tb.id  # sanity check
    finally:
        reset_session_tenant()
