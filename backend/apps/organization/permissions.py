"""Permissions métier liées aux rôles et au service informatique."""

from __future__ import annotations

from rest_framework.permissions import BasePermission

from .models import Role


def _is_active(user) -> bool:
    return bool(user and user.is_authenticated and getattr(user, "est_actif", False))


def _is_it_department(user) -> bool:
    departement = getattr(user, "departement", None)
    return bool(departement and departement.est_service_it)


class IsActiveEmploye(BasePermission):
    message = "Ce compte employé est désactivé."

    def has_permission(self, request, view) -> bool:
        return _is_active(request.user)


class IsAdminIT(BasePermission):
    message = "Action réservée à l'administrateur du service informatique."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return _is_active(user) and user.role == Role.ADMIN_IT and _is_it_department(user)


class IsITDepartment(BasePermission):
    """Accès en lecture réservé aux comptes actifs du service informatique."""

    message = "Cette ressource est réservée au service informatique."

    def has_permission(self, request, view) -> bool:
        return _is_active(request.user) and _is_it_department(request.user)


class IsGestionnaireStockIT(BasePermission):
    message = "Action réservée au gestionnaire de stock du service informatique."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return (
            _is_active(user)
            and user.role == Role.GESTIONNAIRE_STOCK
            and _is_it_department(user)
        )


class IsStockOperatorIT(BasePermission):
    """Opérations de stock : administrateur IT ou gestionnaire de stock IT."""

    message = (
        "Action réservée à l'administrateur ou au gestionnaire de stock du "
        "service informatique."
    )

    def has_permission(self, request, view) -> bool:
        user = request.user
        return (
            _is_active(user)
            and user.role in (Role.ADMIN_IT, Role.GESTIONNAIRE_STOCK)
            and _is_it_department(user)
        )


class IsSameDepartmentOrIT(BasePermission):
    """Un département ne voit que ses données ; l'IT voit tout."""

    message = "Vous ne pouvez consulter que les données de votre département."

    def has_permission(self, request, view) -> bool:
        return _is_active(request.user)

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if _is_it_department(user):
            return True

        target = (
            getattr(obj, "departement", None)
            or getattr(obj, "departement_actuel", None)
            or getattr(obj, "dept_destinataire", None)
            or getattr(obj, "departement_retour", None)
        )
        return target is not None and target.pk == user.departement_id
