"""Permissions DRF génériques, indépendantes des rôles métier.

Les permissions liées aux rôles (ADMIN_IT, GESTIONNAIRE_STOCK) appartiennent
à `apps.organization.permissions` : `core` ne connaît pas le modèle Employe.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsActiveUser(BasePermission):
    """Refuse tout compte désactivé, même porteur d'un JWT encore valide."""

    message = "Ce compte employé est désactivé."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and getattr(user, "est_actif", False))


class ReadOnly(BasePermission):
    """Autorise uniquement les méthodes sûres (GET, HEAD, OPTIONS)."""

    message = "Cette ressource est en lecture seule."

    def has_permission(self, request, view) -> bool:
        return request.method in SAFE_METHODS


class IsDjangoSuperuser(BasePermission):
    """Réserve l'accès aux seuls superutilisateurs Django (``is_superuser``)."""

    message = "Accès réservé au superutilisateur Django."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)
