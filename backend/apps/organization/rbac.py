"""Catalogue de permissions et résolution des privilèges par rôle.

Les rôles système (ADMIN_IT, OPERATEUR_IT, EMPLOYE) sont définis ici avec
leurs privilèges par défaut ; seuls ceux d'OPERATEUR_IT sont ajustables. Les rôles personnalisés sont persistés dans
``RoleMetier`` et peuvent être créés/modifiés par un administrateur IT.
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

# Alias historique pour les imports éventuels.
DEFAULT_ROLE_PERMISSIONS = {
    code: definition["permissions"]
    for code, definition in SYSTEM_ROLE_DEFINITIONS.items()
}

SYSTEM_ROLE_CODES = tuple(SYSTEM_ROLE_DEFINITIONS)


def permissions_for_role(role_code: str) -> tuple[str, ...]:
    """Retourne les permissions effectives d'un code rôle."""
    if not role_code:
        return ()
    # ADMIN_IT et EMPLOYE sont figés : résolus sans requête. OPERATEUR_IT est
    # ajustable par ADMIN_IT et se lit donc en base, comme un rôle personnalisé.
    if role_code in DEFAULT_ROLE_PERMISSIONS and role_code != OPERATEUR_IT:
        return tuple(DEFAULT_ROLE_PERMISSIONS[role_code])
    try:
        from .models import RoleMetier
    except Exception:  # pragma: no cover - import circulaire au démarrage
        RoleMetier = None
    if RoleMetier is not None:
        role = RoleMetier.objects.filter(code=role_code).only("permissions").first()
        if role is not None:
            return tuple(
                code
                for code in (role.permissions or [])
                if code in PERMISSIONS_BY_CODE
            )
    return tuple(DEFAULT_ROLE_PERMISSIONS.get(role_code, ()))


def user_permissions(user) -> tuple[str, ...]:
    """Permissions effectives d'un employé (superutilisateur = toutes)."""
    if not user or not getattr(user, "is_authenticated", False):
        return ()
    if getattr(user, "is_superuser", False):
        return ALL_PERMISSION_CODES
    if not getattr(user, "est_actif", False):
        return ()
    return permissions_for_role(getattr(user, "role", ""))


def user_has_permission(user, permission_code: str, *, require_it: bool = True) -> bool:
    """Indique si l'utilisateur possède un privilège (et appartient à l'IT si requis)."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    if not getattr(user, "est_actif", False):
        return False
    if require_it:
        departement = getattr(user, "departement", None)
        if not (departement and getattr(departement, "est_service_it", False)):
            return False
    return permission_code in user_permissions(user)



def user_can_handle_snmp_mismatch(user) -> bool:
    """Audience des alertes SNMP : ADMIN_IT et Opérateur IT actifs du service IT."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    if not getattr(user, "est_actif", False):
        return False
    departement = getattr(user, "departement", None)
    if not (departement and getattr(departement, "est_service_it", False)):
        return False
    if getattr(user, "role", None) not in IT_ROLES:
        return False
    return "corriger_equipement_snmp" in user_permissions(user)
