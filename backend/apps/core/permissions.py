"""Permissions DRF génériques, indépendantes des rôles métier.

Les permissions liées aux rôles (ADMIN_IT, OPERATEUR_IT) appartiennent
à `apps.organization.permissions` : `core` ne connaît pas le modèle Employe.
"""

from rest_framework.permissions import BasePermission


class IsDjangoSuperuser(BasePermission):
    """Réserve l'accès aux seuls superutilisateurs Django (``is_superuser``)."""

    message = "Accès réservé au superutilisateur Django."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)
