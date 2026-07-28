"""Root URL configuration; app routers are included per app."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/", include("users.urls")),
    path("api/", include("onboarding.urls")),
    path("api/", include("invoices.urls")),
    path("api/", include("followups.urls")),
    path("api/dataentry/", include("dataentry.urls")),
    path("api/ai-audit/", include("ai_audit.urls")),
    path("api/dashboard/", include("dashboard.urls")),
    path("api/integrations/", include("integrations.urls")),
]
