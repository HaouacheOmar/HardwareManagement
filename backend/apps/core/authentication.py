"""Authentification JWT transportée par cookie HttpOnly.

Le jeton d'accès est lu dans le cookie posé par la connexion, jamais dans un
en-tête `Authorization` géré par le front. Les requêtes mutatives sont en plus
protégées par CSRF (double-submit cookie), conformément à IMPLEMENTATION.md §5.1.
"""

from __future__ import annotations

from django.conf import settings
from rest_framework.authentication import CSRFCheck
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import get_md5_hash_password


def _dummy_get_response(request: Request) -> None:  # pragma: no cover - requis par Django
    return None


def enforce_csrf(request: Request) -> None:
    """Vérifie le jeton CSRF de toutes les méthodes mutatives."""

    check = CSRFCheck(_dummy_get_response)
    check.process_request(request)
    reason = check.process_view(request, None, (), {})
    if reason:
        raise PermissionDenied(f"Échec de vérification CSRF : {reason}")


def token_matches_password(token, user) -> bool:
    """Faux si le mot de passe a changé depuis l'émission du jeton."""
    return not jwt_settings.CHECK_REVOKE_TOKEN or token.get(
        jwt_settings.REVOKE_TOKEN_CLAIM
    ) == get_md5_hash_password(user.password)


class CookieJWTAuthentication(JWTAuthentication):
    """Lit l'access token depuis le cookie HttpOnly et contrôle le compte."""

    def authenticate(self, request: Request):
        header = self.get_header(request)
        raw_token = self.get_raw_token(header) if header is not None else None
        if raw_token is None:
            raw_token = request.COOKIES.get(settings.JWT_AUTH_COOKIE)

        # Pas de jeton : requête anonyme. Les vues publiques (login, refresh,
        # schema) restent accessibles ; les vues protégées renvoient 401.
        if raw_token is None:
            return None

        validated_token = self.get_validated_token(raw_token)
        user = self.get_user(validated_token)

        if request.method not in SAFE_METHODS:
            enforce_csrf(request)

        return user, validated_token

    def get_user(self, validated_token):
        """Résout l'employé et applique le contrôle `est_actif` du domaine.

        simplejwt vérifie par défaut `user.is_active` ; le modèle Employe du
        projet expose `est_actif`. On remplace donc ce contrôle pour rester
        aligné sur le PRD (UC-01) sans ajouter d'alias artificiel au modèle.
        """

        user_id = validated_token.get(jwt_settings.USER_ID_CLAIM)
        if user_id is None:
            raise InvalidToken("Le jeton ne contient aucun identifiant utilisateur.")

        try:
            user = self.user_model.objects.select_related("departement").get(
                **{jwt_settings.USER_ID_FIELD: user_id}
            )
        except self.user_model.DoesNotExist as exc:
            raise AuthenticationFailed(
                "Utilisateur introuvable.",
                code="user_not_found",
            ) from exc

        if not getattr(user, "est_actif", False):
            raise AuthenticationFailed(
                "Ce compte employé est désactivé.",
                code="account_disabled",
            )

        if not token_matches_password(validated_token, user):
            raise AuthenticationFailed(
                "Le mot de passe a changé, reconnectez-vous.",
                code="password_changed",
            )

        return user


def issue_tokens_for_user(user) -> tuple[str, str]:
    """Retourne (access_token, refresh_token) pour un employé authentifié."""

    refresh = RefreshToken.for_user(user)
    return str(refresh.access_token), str(refresh)


def blacklist_refresh_token(raw_token: str) -> None:
    """Invalide un refresh token ; silencieux s'il est déjà expiré/blacklisté."""

    try:
        RefreshToken(raw_token).blacklist()
    except TokenError:
        return
