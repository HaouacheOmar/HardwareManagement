"""Catalogue de permissions et résolution des privilèges par rôle.

Les rôles système (ADMIN_IT, OPERATEUR_IT, EMPLOYE) sont définis ici avec leurs
privilèges par défaut ; seuls ceux d'OPERATEUR_IT sont ajustables. Les rôles
personnalisés vivent en base (``RoleMetier``) et sont gérés par un ADMIN_IT.
"""

from __future__ import annotations

ADMIN_IT = "ADMIN_IT"
OPERATEUR_IT = "OPERATEUR_IT"
EMPLOYE = "EMPLOYE"

IT_ROLES = (ADMIN_IT, OPERATEUR_IT)

PERMISSION_CATALOG = [
    {
        "code": "gerer_roles",
        "libelle": "Gérer les rôles et privilèges",
        "categorie": "Administration",
        "description": (
            "Créer, modifier et supprimer des rôles personnalisés et "
            "attribuer leurs privilèges."
        ),
    },
    {
        "code": "gerer_organisation",
        "libelle": "Gérer les départements",
        "categorie": "Administration",
        "description": "Créer et modifier les départements de l'entreprise.",
    },
    {
        "code": "gerer_employes",
        "libelle": "Gérer les comptes employés",
        "categorie": "Administration",
        "description": (
            "Créer, modifier, activer/désactiver les comptes et réinitialiser "
            "les mots de passe."
        ),
    },
    {
        "code": "gerer_catalogue",
        "libelle": "Gérer le catalogue",
        "categorie": "Catalogue",
        "description": (
            "Gérer les types d'équipements et de consommables ainsi que les "
            "fiches physiques."
        ),
    },
    {
        "code": "gerer_stock",
        "libelle": "Gérer les mouvements de stock",
        "categorie": "Stock",
        "description": (
            "Enregistrer les approvisionnements, affectations, dotations et "
            "retraits de consommables."
        ),
    },
    {
        "code": "gerer_suivi",
        "libelle": "Gérer le suivi et les diagnostics",
        "categorie": "Suivi",
        "description": (
            "Installer des consommables, enregistrer des relevés et "
            "diagnostiquer les retours."
        ),
    },
    {
        "code": "corriger_equipement_snmp",
        "libelle": "Corriger les fiches et adresses IP SNMP",
        "categorie": "Supervision SNMP",
        "description": (
            "Voir les alertes d'incohérence SNMP et corriger le numéro de "
            "série de la fiche ou l'adresse IP de l'équipement."
        ),
    },
]

PERMISSIONS_BY_CODE = {item["code"]: item for item in PERMISSION_CATALOG}
ALL_PERMISSION_CODES = tuple(PERMISSIONS_BY_CODE)

SYSTEM_ROLE_DEFINITIONS = {
    ADMIN_IT: {
        "libelle": "Administrateur IT",
        "description": "Administre le service informatique et l'ensemble du parc.",
        "permissions": list(ALL_PERMISSION_CODES),
    },
    OPERATEUR_IT: {
        "libelle": "Opérateur IT",
        "description": (
            "Gère le catalogue, le stock, le suivi d'exploitation et la "
            "supervision SNMP du service informatique."
        ),
        "permissions": [
            "gerer_catalogue",
            "gerer_stock",
            "gerer_suivi",
            "corriger_equipement_snmp",
        ],
    },
    EMPLOYE: {
        "libelle": "Employé",
        "description": "Accède aux équipements et consommables de son département.",
        "permissions": [],
    },
}

# Privilèges par défaut, accessibles directement par code de rôle.
DEFAULT_ROLE_PERMISSIONS = {
    code: definition["permissions"]
    for code, definition in SYSTEM_ROLE_DEFINITIONS.items()
}

SYSTEM_ROLE_CODES = tuple(SYSTEM_ROLE_DEFINITIONS)


def permissions_for_role(role_code: str, *, roles=None) -> tuple[str, ...]:
    """Retourne les privilèges d'un rôle à partir de son code.

    Pour traiter une liste d'employés, passez ``roles`` (code -> RoleMetier)
    déjà chargé : cela évite une requête SQL par employé.
    """
    # ADMIN_IT et EMPLOYE sont figés : inutile de lire la base.
    if role_code in DEFAULT_ROLE_PERMISSIONS and role_code != OPERATEUR_IT:
        return tuple(DEFAULT_ROLE_PERMISSIONS[role_code])

    if roles is None:
        # Import local : `models` importe ce module au démarrage de Django.
        from .models import RoleMetier

        role = RoleMetier.objects.filter(code=role_code).only("permissions").first()
    else:
        role = roles.get(role_code)

    if role is None:
        return tuple(DEFAULT_ROLE_PERMISSIONS.get(role_code, ()))
    return tuple(code for code in (role.permissions or []) if code in PERMISSIONS_BY_CODE)


def user_permissions(user, *, roles=None) -> tuple[str, ...]:
    """Privilèges effectifs d'un employé (un superutilisateur les a tous)."""
    if not user or not user.is_authenticated:
        return ()
    if user.is_superuser:
        return ALL_PERMISSION_CODES
    if not user.est_actif:
        return ()
    return permissions_for_role(user.role, roles=roles)


def user_has_permission(user, permission_code: str, *, require_it: bool = True) -> bool:
    """Indique si l'employé possède un privilège (et appartient à l'IT si requis)."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if require_it and not user.est_du_service_it:
        return False
    return permission_code in user_permissions(user)


def user_can_handle_snmp_mismatch(user) -> bool:
    """Alertes SNMP : réservées à l'ADMIN_IT et à l'Opérateur IT du service IT."""
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or (
        user.role in IT_ROLES
        and user_has_permission(user, "corriger_equipement_snmp")
    )
