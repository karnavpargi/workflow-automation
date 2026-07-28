"""Platform integration management services.

Public interface for listing, toggling, and bulk-managing per-tenant
platform availability. Other apps MUST go through these functions rather
than querying PlatformRegistry or PlatformToggle directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tenants.models import Tenant
    from users.models import User

from django.db import transaction
from django.utils import timezone

from integrations.models import PlatformRegistry, PlatformToggle

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class PlatformNotFound(Exception):
    """Raised when slug does not exist in PlatformRegistry."""


class MinimumPlatformConstraintViolation(Exception):
    """Raised when disabling would leave zero enabled platforms."""


class BulkSizeExceeded(Exception):
    """Raised when bulk request exceeds 12 items."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def initialize_toggles_for_tenant(tenant: Tenant) -> None:
    """Bulk-create a disabled PlatformToggle for every PlatformRegistry entry.

    This is called during tenant creation to ensure every tenant starts
    with a full set of toggle rows (all disabled). Uses
    ``ignore_conflicts=True`` so the operation is idempotent — safe to
    call multiple times without raising on duplicates.

    Args:
        tenant: The newly created tenant to initialize toggles for.
    """
    entries = PlatformRegistry.objects.all()
    toggles = [
        PlatformToggle(tenant=tenant, platform=entry, enabled=False)
        for entry in entries
    ]
    PlatformToggle.objects.bulk_create(toggles, ignore_conflicts=True)


def list_platforms(tenant: Tenant) -> list[dict]:
    """Return all registry entries with per-tenant enabled status.

    Performs a left-join of PlatformRegistry with PlatformToggle for
    the given tenant. Registry entries without a corresponding toggle
    row default to ``enabled=False``.

    Args:
        tenant: The tenant whose platform statuses are being queried.

    Returns:
        A list of dicts, one per registry entry, each containing:
        ``slug``, ``display_name``, ``category``, and ``enabled``.
    """
    registry_entries = PlatformRegistry.objects.all().order_by("slug")

    # Build a lookup dict of existing toggles for O(1) access by platform_id.
    toggles = PlatformToggle.objects.filter(tenant=tenant).values_list(
        "platform_id", "enabled"
    )
    toggle_map: dict[int, bool] = dict(toggles)

    result: list[dict] = []
    for entry in registry_entries:
        result.append(
            {
                "slug": entry.slug,
                "display_name": entry.display_name,
                "category": entry.category,
                "enabled": toggle_map.get(entry.pk, False),
            }
        )

    return result


def toggle_platform(tenant: Tenant, slug: str, enabled: bool, actor: User) -> dict:
    """Enable or disable a single platform for a tenant.

    Validates that the slug exists in the registry, enforces the
    minimum-one-enabled constraint when disabling, and emits audit +
    workflow events on actual state transitions. The operation is
    idempotent: toggling to the current state is a no-op.

    Args:
        tenant: The tenant whose platform toggle is being modified.
        slug: The platform registry slug to toggle.
        enabled: Desired enabled state.
        actor: The user performing the action.

    Returns:
        A dict with ``slug`` and ``enabled`` reflecting the persisted state.

    Raises:
        PlatformNotFound: If the slug does not exist in PlatformRegistry.
        MinimumPlatformConstraintViolation: If disabling would leave
            zero enabled platforms for the tenant.
    """
    platform = PlatformRegistry.objects.filter(slug=slug).first()
    if platform is None:
        raise PlatformNotFound(f"Platform '{slug}' not found")

    with transaction.atomic():
        # Lock all tenant toggle rows to serialise constraint checks.
        locked_qs = PlatformToggle.objects.select_for_update().filter(tenant=tenant)
        # Force evaluation of the queryset to acquire locks.
        list(locked_qs)

        # Get or create the toggle for this platform.
        toggle, created = PlatformToggle.objects.get_or_create(
            tenant=tenant, platform=platform, defaults={"enabled": enabled}
        )

        # Idempotent: if already in desired state, return early.
        if not created and toggle.enabled == enabled:
            return {"slug": slug, "enabled": enabled}

        # Minimum constraint: if disabling, ensure at least one remains.
        if not enabled:
            enabled_count = locked_qs.filter(enabled=True).count()
            if toggle.enabled and enabled_count <= 1:
                raise MinimumPlatformConstraintViolation(
                    f"Cannot disable '{slug}': at least one platform "
                    "must remain enabled"
                )

        # Persist state change (only needed if not freshly created).
        if not created:
            toggle.enabled = enabled
            toggle.save(update_fields=["enabled", "updated_at"])

        # Side effects: audit log and workflow event.
        event_name = (
            "integration.platform.enabled"
            if enabled
            else "integration.platform.disabled"
        )

        from audit.services import log as audit_log

        audit_log(
            tenant=tenant,
            actor=actor,
            event=event_name,
            payload={"slug": slug},
        )

        from workflows.services import emit_event

        now = timezone.now().isoformat()

        transaction.on_commit(
            lambda: emit_event(
                tenant=tenant,
                name=event_name,
                payload={
                    "tenant_id": tenant.pk,
                    "slug": slug,
                    "timestamp": now,
                },
                task_name="workflows.tasks.run_handler",
                entity_id=str(toggle.pk),
                step="platform_toggle",
            )
        )

    return {"slug": slug, "enabled": enabled}


def bulk_toggle_platforms(
    tenant: Tenant, changes: list[dict], actor: User
) -> list[dict]:
    """Atomically apply a batch of toggle changes (max 12).

    Validates batch size, resolves all slugs, acquires row-level locks,
    computes the resulting enabled count, and applies changes only if the
    minimum-platform constraint is satisfied. Emits one audit log entry
    and one workflow event per actual state transition.

    Args:
        tenant: The tenant whose platform toggles are being modified.
        changes: A list of dicts, each containing ``slug`` (str) and
            ``enabled`` (bool) keys.
        actor: The user performing the action.

    Returns:
        A list of dicts with ``slug`` and ``enabled`` for each change applied.

    Raises:
        BulkSizeExceeded: If the batch contains more than 12 items.
        PlatformNotFound: If any slug does not exist in PlatformRegistry.
        MinimumPlatformConstraintViolation: If applying all changes would
            leave fewer than 1 platform enabled for the tenant.
    """
    # 1. Validate batch size.
    if len(changes) > 12:
        raise BulkSizeExceeded("Bulk update limited to 12 platforms")

    # 2. Resolve all slugs to PlatformRegistry objects.
    slugs = [c["slug"] for c in changes]
    platforms = PlatformRegistry.objects.filter(slug__in=slugs)
    platform_map: dict[str, PlatformRegistry] = {p.slug: p for p in platforms}

    for slug in slugs:
        if slug not in platform_map:
            raise PlatformNotFound(f"Platform '{slug}' not found")

    # 3. Atomic operation with row-level locking.
    with transaction.atomic():
        # Lock all tenant toggle rows to serialise constraint checks.
        locked_qs = PlatformToggle.objects.select_for_update().filter(tenant=tenant)
        locked_toggles = list(locked_qs)

        # Build a lookup of current enabled state by platform_id.
        current_state: dict[int, bool] = {
            t.platform_id: t.enabled for t in locked_toggles
        }

        # Compute resulting enabled count after all changes.
        # Start with the set of currently-enabled platform IDs.
        enabled_platform_ids = {
            pid for pid, enabled in current_state.items() if enabled
        }

        # Apply proposed changes to the set.
        for change in changes:
            platform = platform_map[change["slug"]]
            if change["enabled"]:
                enabled_platform_ids.add(platform.pk)
            else:
                enabled_platform_ids.discard(platform.pk)

        if len(enabled_platform_ids) < 1:
            raise MinimumPlatformConstraintViolation(
                "Bulk update rejected: at least one platform must remain enabled"
            )

        # Apply each change and track state transitions.
        results: list[dict] = []
        transitions: list[tuple[str, bool, PlatformToggle]] = []

        for change in changes:
            slug = change["slug"]
            enabled = change["enabled"]
            platform = platform_map[slug]

            toggle, created = PlatformToggle.objects.get_or_create(
                tenant=tenant,
                platform=platform,
                defaults={"enabled": enabled},
            )

            # Determine if this is an actual state transition.
            if created:
                # Freshly created with desired state; transition if enabled != default.
                if enabled:
                    transitions.append((slug, enabled, toggle))
            elif toggle.enabled != enabled:
                toggle.enabled = enabled
                toggle.save(update_fields=["enabled", "updated_at"])
                transitions.append((slug, enabled, toggle))

            results.append({"slug": slug, "enabled": enabled})

        # Emit side effects for actual state transitions.
        from audit.services import log as audit_log
        from workflows.services import emit_event

        now = timezone.now().isoformat()

        for slug, enabled, toggle in transitions:
            event_name = (
                "integration.platform.enabled"
                if enabled
                else "integration.platform.disabled"
            )

            audit_log(
                tenant=tenant,
                actor=actor,
                event=event_name,
                payload={"slug": slug},
            )

            # Capture loop variables for the on_commit closure.
            def _make_commit_hook(
                t=tenant,
                ev=event_name,
                s=slug,
                ts=now,
                pk=str(toggle.pk),
            ):  # type: ignore[assignment]
                def _hook():
                    emit_event(
                        tenant=t,
                        name=ev,
                        payload={
                            "tenant_id": t.pk,
                            "slug": s,
                            "timestamp": ts,
                        },
                        task_name="workflows.tasks.run_handler",
                        entity_id=pk,
                        step="platform_toggle",
                    )

                return _hook

            transaction.on_commit(_make_commit_hook())

    return results
