"""Per-tenant integration configuration."""

from django.core.validators import RegexValidator
from django.db import models


class IntegrationConfig(models.Model):
    """Credentials and flags for one integration kind per tenant.

    Attributes:
        tenant: Owning tenant.
        kind: One of CRM, BILLING, STORAGE, CHAT, EMAIL.
        vendor: Vendor identifier for the kind (e.g. "minio", "nextcloud"
            for STORAGE). Defaults to "minio" for backward compatibility.
        credentials: JSON blob of vendor credentials (encrypted at rest later).
        is_active: Whether this config is currently used.
    """

    class Kind(models.TextChoices):
        """Supported integration kinds."""

        CRM = "crm", "CRM"
        BILLING = "billing", "Billing"
        STORAGE = "storage", "Storage"
        CHAT = "chat", "Chat"
        EMAIL = "email", "Email"

    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.CASCADE, related_name="integrations"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    vendor = models.CharField(max_length=20, default="minio", blank=True)
    credentials = models.JSONField(default=dict)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "kind"], name="uniq_tenant_kind"),
        ]


class PlatformRegistry(models.Model):
    """System-wide catalogue of supported third-party platforms.

    Not tenant-scoped (no tenant_id column, no RLS). New platforms can be
    added at runtime without code deploys or migrations.

    Attributes:
        slug: Unique identifier for the platform (lowercase alphanumeric
            and hyphens only).
        display_name: Human-readable name shown in the UI.
        category: Classification of the platform kind.
        created_at: Timestamp when the entry was added to the registry.
    """

    class Category(models.TextChoices):
        """Supported platform categories."""

        CRM = "crm", "CRM"
        BILLING = "billing", "Billing"
        STORAGE = "storage", "Storage"
        CHAT = "chat", "Chat"
        EMAIL = "email", "Email"
        PROJECT_MANAGEMENT = "project_management", "Project Management"
        FORMS = "forms", "Forms"
        DOCUMENTATION = "documentation", "Documentation"
        ERP = "erp", "ERP"

    slug = models.CharField(
        max_length=50,
        unique=True,
        validators=[
            RegexValidator(
                regex=r"^[a-z0-9-]+$",
                message="Slug must contain only lowercase letters,"
                " digits, and hyphens.",
            ),
        ],
    )
    display_name = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=Category.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "platform registries"

    def __str__(self) -> str:
        """Return the display name of the platform."""
        return self.display_name


class PlatformToggle(models.Model):
    """Per-tenant platform availability toggle.

    Each record indicates whether a specific platform from the
    PlatformRegistry is enabled or disabled for a given tenant.
    Tenant-scoped and protected by Row-Level Security.

    Attributes:
        tenant: Owning tenant.
        platform: The platform registry entry being toggled.
        enabled: Whether the platform is enabled for this tenant.
        updated_at: Timestamp of the last state change.
    """

    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="platform_toggles",
    )
    platform = models.ForeignKey(
        PlatformRegistry,
        on_delete=models.CASCADE,
        related_name="platform_toggles",
    )
    enabled = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "platform"],
                name="uniq_tenant_platform",
            ),
        ]

    def __str__(self) -> str:
        """Return tenant slug + platform slug + enabled state."""
        return f"{self.tenant.slug}:{self.platform.slug}={self.enabled}"
