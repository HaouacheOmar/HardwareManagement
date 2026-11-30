"""Extension OpenAPI documentant l'authentification par cookie HttpOnly.

drf-spectacular découvre automatiquement les extensions déclarées dans un
module `schema.py` d'une application installée.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension


class CookieJWTAuthenticationScheme(OpenApiAuthenticationExtension):
    """Expose le cookie d'accès dans Swagger UI (`cookieAuth`)."""

    target_class = "apps.core.authentication.CookieJWTAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema) -> dict[str, Any]:
        return {
            "type": "apiKey",
            "in": "cookie",
            "name": settings.JWT_AUTH_COOKIE,
            "description": (
                "JWT d'accès déposé par la connexion dans un cookie HttpOnly. "
                "Les requêtes mutatives exigent également l'en-tête X-CSRFToken."
            ),
        }
