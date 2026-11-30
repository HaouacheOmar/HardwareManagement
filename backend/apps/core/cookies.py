"""Dépôt et suppression des jetons JWT dans des cookies HttpOnly.

Les jetons ne sont jamais exposés au JavaScript (pas de localStorage) :
le front React s'appuie uniquement sur le cookie `csrftoken` lisible,
le reste étant marqué HttpOnly (voir IMPLEMENTATION.md §5.1).
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpResponseBase


def _is_secure() -> bool:
    """En production les cookies sont `Secure` ; en dev ils restent en HTTP."""
    return bool(getattr(settings, "AUTH_COOKIE_SECURE", not settings.DEBUG))


def set_auth_cookies(
    response: HttpResponseBase,
    *,
    access_token: str,
    refresh_token: str,
) -> None:
    """Dépose l'access token (toutes routes) et le refresh token (auth only)."""

    access_max_age = int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds())
    refresh_max_age = int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds())

    response.set_cookie(
        key=settings.JWT_AUTH_COOKIE,
        value=str(access_token),
        max_age=access_max_age,
        httponly=True,
        secure=_is_secure(),
        samesite="Lax",
        path="/",
    )
    response.set_cookie(
        key=settings.JWT_REFRESH_COOKIE,
        value=str(refresh_token),
        max_age=refresh_max_age,
        httponly=True,
        secure=_is_secure(),
        samesite="Lax",
        path=settings.JWT_REFRESH_COOKIE_PATH,
    )


def clear_auth_cookies(response: HttpResponseBase) -> None:
    """Supprime les deux cookies d'authentification (déconnexion)."""

    response.delete_cookie(settings.JWT_AUTH_COOKIE, path="/")
    response.delete_cookie(settings.JWT_REFRESH_COOKIE, path=settings.JWT_REFRESH_COOKIE_PATH)
