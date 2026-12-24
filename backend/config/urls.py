from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.core.views import ApiDocsView, ApiSchemaView, health_check

urlpatterns = [
    path("healthz", health_check),
    path("healthz/", health_check, name="healthz"),
    path("admin/", admin.site.urls),

    # OpenAPI 3 Schema & Swagger UI (désactivés en production par défaut)
    path("api/schema/", ApiSchemaView.as_view(), name="schema"),
    path("api/docs/", ApiDocsView.as_view(url_name="schema"), name="swagger-ui"),

    # Modular Domain APIs (v1)
    path("api/v1/", include("apps.organization.urls")),
    path("api/v1/catalog/", include("apps.catalog.urls")),
    path("api/v1/inventory/", include("apps.inventory.urls")),
    path("api/v1/tracking/", include("apps.tracking.urls")),
]

if settings.DEBUG:
    import debug_toolbar

    urlpatterns = [
        path("__debug__/", include(debug_toolbar.urls)),
        *urlpatterns,
        *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
    ]
