"""Tests for PlatformRegistry and PlatformToggle model validation and constraints."""

import re

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from hypothesis import given, settings
from hypothesis import strategies as st

from integrations.models import PlatformRegistry, PlatformToggle

EXPECTED_SLUGS = {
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
}


@pytest.mark.django_db
class TestPlatformRegistrySlugValidation:
    """Slug regex validator accepts valid slugs and rejects invalid ones."""

    @pytest.mark.parametrize(
        "slug",
        ["a", "abc-123", "my-platform", "a-b-c-d", "valid-slug-123", "hello"],
    )
    def test_valid_slugs_accepted(self, slug):
        """Valid slugs matching ^[a-z0-9-]+$ pass full_clean."""
        entry = PlatformRegistry(slug=slug, display_name="Test", category="crm")
        entry.full_clean()  # Should not raise

    @pytest.mark.parametrize(
        "slug,reason",
        [
            ("ABC", "uppercase letters"),
            ("has space", "contains space"),
            ("has_underscore", "contains underscore"),
            ("has.dot", "contains dot"),
            ("CAPS", "all uppercase"),
            ("special@char", "contains @"),
            ("semi;colon", "contains semicolon"),
            ("slash/char", "contains slash"),
        ],
    )
    def test_invalid_slugs_rejected(self, slug, reason):
        """Slugs not matching ^[a-z0-9-]+$ raise ValidationError."""
        entry = PlatformRegistry(slug=slug, display_name="Bad", category="crm")
        with pytest.raises(ValidationError):
            entry.full_clean()

    def test_empty_slug_rejected(self):
        """Empty string slug is rejected."""
        entry = PlatformRegistry(slug="", display_name="Bad", category="crm")
        with pytest.raises(ValidationError):
            entry.full_clean()

    def test_slug_too_long_rejected(self):
        """Slug exceeding 50 characters is rejected."""
        entry = PlatformRegistry(slug="a" * 51, display_name="Bad", category="crm")
        with pytest.raises(ValidationError):
            entry.full_clean()


@pytest.mark.django_db
class TestPlatformRegistryUniqueSlug:
    """Unique constraint on PlatformRegistry slug rejects duplicates."""

    def test_duplicate_slug_raises_integrity_error(self):
        """Inserting a duplicate slug raises IntegrityError."""
        PlatformRegistry.objects.create(
            slug="test-platform", display_name="First", category="crm"
        )
        with pytest.raises(IntegrityError):
            PlatformRegistry.objects.create(
                slug="test-platform", display_name="Second", category="billing"
            )


@pytest.mark.django_db
class TestPlatformToggleUniqueConstraint:
    """Unique constraint on PlatformToggle (tenant, platform) pair."""

    def test_duplicate_tenant_platform_pair_raises_integrity_error(self):
        """Creating two toggles for the same tenant+platform raises IntegrityError."""
        from tenants import services as tenant_services
        from users.models import User

        user = User.objects.create_user(
            email="toggle@test.io", password="pass", username="toggleuser"
        )
        tenant = tenant_services.create_tenant(
            name="Toggle Co", slug="toggle-co", admin=user
        )
        # Use a fresh platform to avoid conflicts with initialize_toggles
        platform = PlatformRegistry.objects.create(
            slug="unique-test-plat", display_name="Unique Test", category="crm"
        )

        PlatformToggle.objects.create(tenant=tenant, platform=platform, enabled=True)
        with pytest.raises(IntegrityError):
            PlatformToggle.objects.create(
                tenant=tenant, platform=platform, enabled=False
            )


@pytest.mark.django_db
class TestPlatformRegistryCategoryChoices:
    """Category choices enforcement on PlatformRegistry."""

    def test_valid_category_accepted(self):
        """A valid category passes full_clean."""
        entry = PlatformRegistry(
            slug="cat-test", display_name="Category Test", category="crm"
        )
        entry.full_clean()  # Should not raise

    def test_invalid_category_rejected(self):
        """An invalid category raises ValidationError on full_clean."""
        entry = PlatformRegistry(
            slug="bad-cat", display_name="Bad Category", category="invalid_category"
        )
        with pytest.raises(ValidationError):
            entry.full_clean()


@pytest.mark.django_db
class TestPlatformRegistrySeedData:
    """Seed data presence: all 12 platforms exist after migration."""

    def test_all_12_platforms_exist(self):
        """The registry contains exactly 12 seeded platforms."""
        count = PlatformRegistry.objects.count()
        assert count >= 12, f"Expected at least 12 platforms, got {count}"

    def test_all_expected_slugs_present(self):
        """All 12 expected platform slugs are present in the registry."""
        existing_slugs = set(
            PlatformRegistry.objects.filter(slug__in=EXPECTED_SLUGS).values_list(
                "slug", flat=True
            )
        )
        missing = EXPECTED_SLUGS - existing_slugs
        assert not missing, f"Missing platform slugs: {missing}"


# Feature: platform-integrations, Property 3: Duplicate slug rejection
@pytest.mark.django_db(transaction=True)
@given(
    slug=st.from_regex(r"^[a-z0-9-]+$", fullmatch=True).filter(
        lambda s: 1 <= len(s) <= 50
    )
)
@settings(max_examples=100)
def test_property_3_duplicate_slug_rejection(slug):
    """For any slug already in the registry, inserting another with the
    same slug raises an error and leaves the registry unchanged.

    **Validates: Requirements 1.4**
    """
    from integrations.models import PlatformRegistry

    # Skip if slug collides with seeded data (we test fresh slugs only)
    if PlatformRegistry.objects.filter(slug=slug).exists():
        return

    # Create the first entry
    PlatformRegistry.objects.create(slug=slug, display_name="First", category="crm")
    count_before = PlatformRegistry.objects.filter(slug=slug).count()

    # Attempt to create a duplicate
    with pytest.raises(IntegrityError):
        PlatformRegistry.objects.create(
            slug=slug, display_name="Second", category="billing"
        )

    # Registry unchanged (still exactly one with this slug)
    count_after = PlatformRegistry.objects.filter(slug=slug).count()
    assert count_after == count_before

    # Cleanup
    PlatformRegistry.objects.filter(slug=slug).delete()


SLUG_PATTERN = re.compile(r"^[a-z0-9-]+$")


# Feature: platform-integrations, Property 1: Slug format validation
@pytest.mark.django_db
@given(candidate=st.text(min_size=0, max_size=60))
@settings(max_examples=100)
def test_property_1_slug_format_validation(candidate):
    """For any string, the validator accepts if and only if it matches
    ^[a-z0-9-]+$ and len <= 50, rejects otherwise.

    **Validates: Requirements 1.2**
    """
    entry = PlatformRegistry(slug=candidate, display_name="Test", category="crm")
    should_pass = bool(SLUG_PATTERN.match(candidate)) and 0 < len(candidate) <= 50

    if should_pass:
        # Exclude uniqueness validation - we only test format here
        # (Property 3 covers duplicates)
        entry.full_clean(validate_unique=False)  # Should not raise
    else:
        with pytest.raises(ValidationError):
            entry.full_clean(validate_unique=False)
