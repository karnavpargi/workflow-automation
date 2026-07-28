"""Create PlatformRegistry model and seed initial platform data."""

import django.core.validators
from django.db import migrations, models


def seed_platforms(apps, schema_editor):
    """Seed the PlatformRegistry with the 12 initial supported platforms.

    Uses apps.get_model to get the historical model so this migration remains
    safe to run regardless of future model changes.
    """
    PlatformRegistry = apps.get_model("integrations", "PlatformRegistry")
    platforms = [
        {"slug": "hubspot", "display_name": "HubSpot", "category": "crm"},
        {"slug": "google-workspace", "display_name": "Google Workspace", "category": "email"},
        {"slug": "zoho", "display_name": "Zoho", "category": "crm"},
        {"slug": "microsoft-365", "display_name": "Microsoft 365", "category": "email"},
        {"slug": "salesforce", "display_name": "Salesforce", "category": "crm"},
        {"slug": "slack", "display_name": "Slack", "category": "chat"},
        {"slug": "tally", "display_name": "Tally", "category": "forms"},
        {"slug": "notion", "display_name": "Notion", "category": "documentation"},
        {"slug": "sap", "display_name": "SAP", "category": "erp"},
        {"slug": "clickup", "display_name": "ClickUp", "category": "project_management"},
        {"slug": "quickbooks", "display_name": "QuickBooks", "category": "billing"},
        {"slug": "monday-com", "display_name": "Monday.com", "category": "project_management"},
    ]
    PlatformRegistry.objects.bulk_create(
        [PlatformRegistry(**entry) for entry in platforms]
    )


def reverse_seed_platforms(apps, schema_editor):
    """Remove the 12 initially seeded platforms from the registry."""
    PlatformRegistry = apps.get_model("integrations", "PlatformRegistry")
    slugs = [
        "hubspot",
        "google-workspace",
        "zoho",
        "microsoft-365",
        "salesforce",
        "slack",
        "tally",
        "notion",
        "sap",
        "clickup",
        "quickbooks",
        "monday-com",
    ]
    PlatformRegistry.objects.filter(slug__in=slugs).delete()


class Migration(migrations.Migration):
    """Create PlatformRegistry model and seed 12 initial platforms."""

    dependencies = [
        ("integrations", "0002_integrationconfig_vendor"),
    ]

    operations = [
        migrations.CreateModel(
            name="PlatformRegistry",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "slug",
                    models.CharField(
                        max_length=50,
                        unique=True,
                        validators=[
                            django.core.validators.RegexValidator(
                                message="Slug must contain only lowercase letters, digits, and hyphens.",
                                regex="^[a-z0-9-]+$",
                            ),
                        ],
                    ),
                ),
                ("display_name", models.CharField(max_length=100)),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("crm", "CRM"),
                            ("billing", "Billing"),
                            ("storage", "Storage"),
                            ("chat", "Chat"),
                            ("email", "Email"),
                            ("project_management", "Project Management"),
                            ("forms", "Forms"),
                            ("documentation", "Documentation"),
                            ("erp", "ERP"),
                        ],
                        max_length=20,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name_plural": "platform registries",
            },
        ),
        migrations.RunPython(
            code=seed_platforms,
            reverse_code=reverse_seed_platforms,
        ),
    ]
