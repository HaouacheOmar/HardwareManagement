"""Endpoints techniques transverses (santé de l'application)."""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.http import Http404, JsonResponse
from django.views.decorators.http import require_http_methods
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.authentication import SessionAuthentication

from apps.core.authentication import CookieJWTAuthentication
from apps.core.permissions import IsDjangoSuperuser

logger = logging.getLogger(__name__)

HEALTH_CACHE_KEY = "healthz:ping"


class _DocsGateMixin:
    """Masque la documentation OpenAPI lorsque ``API_DOCS_ENABLED`` est faux.

    L'accès est en outre réservé au superutilisateur Django (session admin
    ou JWT), jamais aux comptes métier ``ADMIN_IT``.
    """

    authentication_classes = [SessionAuthentication, CookieJWTAuthentication]
    permission_classes = [IsDjangoSuperuser]

    def dispatch(self, request, *args, **kwargs):
        if not getattr(settings, "API_DOCS_ENABLED", True):
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class ApiSchemaView(_DocsGateMixin, SpectacularAPIView):
    """Schéma OpenAPI, désactivable en production."""


class ApiDocsView(_DocsGateMixin, SpectacularSwaggerView):
    """Interface Swagger UI, désactivable en production."""


def _check_database() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True
    except Exception as exc:
        logger.warning("Healthcheck : base de données indisponible (%s).", exc)
        return False


def _check_cache() -> bool:
    try:
        cache.set(HEALTH_CACHE_KEY, "pong", timeout=5)
        return cache.get(HEALTH_CACHE_KEY) == "pong"
    except Exception as exc:
        logger.warning("Healthcheck : cache indisponible (%s).", exc)
        return False


@require_http_methods(["GET", "HEAD"])
def health_check(request):
    """Sonde de disponibilité pour IIS / le superviseur : base + cache."""
    checks = {
        "database": _check_database(),
        "cache": _check_cache(),
    }
    healthy = all(checks.values())
    return JsonResponse(
        {
            "status": "ok" if healthy else "error",
            "checks": {
                name: "ok" if available else "error"
                for name, available in checks.items()
            },
        },
        status=200 if healthy else 503,
    )
