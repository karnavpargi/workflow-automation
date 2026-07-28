"""Enable RLS on integrations_platformtoggle so it follows the same isolation rule."""

from django.db import migrations

from tenants.rls import enable_rls_on


class Migration(migrations.Migration):
    """Add RLS policy to integrations_platformtoggle."""

    dependencies = [("integrations", "0004_platform_toggle")]

    operations = [
        migrations.RunPython(
            code=lambda apps, schema_editor: enable_rls_on("integrations_platformtoggle"),
            reverse_code=lambda apps, schema_editor: None,
        ),
    ]
