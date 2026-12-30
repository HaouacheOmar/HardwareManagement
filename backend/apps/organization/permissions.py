"""Permissions métier liées aux rôles et au service informatique."""

from __future__ import annotations

from rest_framework.permissions import BasePermission

from .models import Role
from .rbac import user_can_handle_snmp_mismatch, user_has_permission


def _is_active(user) -> bool:
    return bool(user and user.is_authenticated and getattr(user, "est_actif", False))


def _is_it_department(user) -> bool:
    departement = getattr(user, "departement", None)
    return bool(departement and departement.est_service_it)


class IsActiveEmploye(BasePermission):
    message = "Ce compte employé est désactivé."

    def has_permission(self, request, view) -> bool:
        return _is_active(request.user)


class HasRolePermission(BasePermission):
    """Vérifie qu'un compte actif du service IT possède un privilège donné."""

    permission_code = ""
    message = "Action non autorisée."

    def has_permission(self, request, view) -> bool:
        return user_has_permission(
            request.user,
            self.permission_code,
            require_it=True,
        )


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


class CanManageRoles(HasRolePermission):
    permission_code = "gerer_roles"
    message = "Action réservée aux comptes autorisés à gérer les rôles."


class CanManageOrganisation(HasRolePermission):
    permission_code = "gerer_organisation"
    message = "Action réservée aux comptes autorisés à gérer les départements."


class CanManageEmployes(HasRolePermission):
    permission_code = "gerer_employes"
    message = "Action réservée aux comptes autorisés à gérer les employés."


class CanManageCatalogue(HasRolePermission):
    permission_code = "gerer_catalogue"
    message = "Action réservée aux comptes autorisés à gérer le catalogue."


class CanManageStock(HasRolePermission):
    permission_code = "gerer_stock"
    message = "Action réservée aux comptes autorisés à gérer le stock."


class CanManageSuivi(HasRolePermission):
    permission_code = "gerer_suivi"
    message = "Action réservée aux comptes autorisés à gérer le suivi."


class CanCorrectSnmp(HasRolePermission):
    permission_code = "corriger_equipement_snmp"
    message = (
        "Action réservée aux comptes IT autorisés à corriger les fiches "
        "et adresses IP SNMP."
    )


class IsGestionnaireStockIT(BasePermission):
    """Alias historique : opérateur IT du service informatique."""

    message = "Action réservée à l'opérateur IT du service informatique."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return (
            _is_active(user)
            and user.role == Role.OPERATEUR_IT
            and _is_it_department(user)
        )


class CanManageStockOrSuivi(BasePermission):
    """Actions relevant à la fois du stock et du suivi (retrait d'un consommable)."""

    message = "Action réservée aux comptes autorisés à gérer le stock ou le suivi."

    def has_permission(self, request, view) -> bool:
        return user_has_permission(
            request.user,
            "gerer_stock",
            require_it=True,
        ) or user_has_permission(
            request.user,
            "gerer_suivi",
            require_it=True,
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



class IsSnmpMismatchHandler(BasePermission):
    """Alertes SNMP : uniquement ADMIN_IT et Opérateur IT du service informatique."""

    message = (
        "Les alertes d'incohérence SNMP sont réservées à l'administrateur IT "
        "et à l'opérateur IT."
    )

    def has_permission(self, request, view) -> bool:
        return user_can_handle_snmp_mismatch(request.user)
