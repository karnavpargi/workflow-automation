"""Create PlatformToggle model with unique tenant-platform constraint."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Create PlatformToggle model for per-tenant platform availability."""

    dependencies = [
        ("integrations", "0003_platform_registry"),
        ("tenants", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="PlatformToggle",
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
                ("enabled", models.BooleanField(default=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "platform",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="platform_toggles",
                        to="integrations.platformregistry",
                    ),
                ),
                (
                    "tenant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="platform_toggles",
                        to="tenants.tenant",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="platformtoggle",
            constraint=models.UniqueConstraint(
                fields=["tenant", "platform"],
                name="uniq_tenant_platform",
            ),
        ),
    ]
