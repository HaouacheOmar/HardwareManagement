"""Écritures transactionnelles du domaine organisation.

Toute règle métier (unicité, cohérence rôle/département, dernier admin actif)
est appliquée ici, jamais dans les vues.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q

from apps.core.cache import CacheKeys, invalidate
from apps.core.exceptions import BusinessLogicError, ServiceITRequisError

from .models import Departement, Employe, Role, RoleMetier
from .rbac import (
    IT_ROLES,
    OPERATEUR_IT,
    PERMISSION_CATALOG,
    PERMISSIONS_BY_CODE,
    SYSTEM_ROLE_CODES,
    SYSTEM_ROLE_DEFINITIONS,
    permissions_for_role,
    user_permissions,
)

logger = logging.getLogger(__name__)


def _invalidate_departements_cache() -> None:
    transaction.on_commit(lambda: invalidate(CacheKeys.DEPARTEMENTS_ALL))


def _clean_code(code: str) -> str:
    return code.strip().upper()


def _ensure_unique_departement(
    *,
    nom: str,
    code: str,
    exclude_pk: int | None = None,
) -> None:
    queryset = Departement.objects.filter(
        Q(nom_departement__iexact=nom) | Q(code_departement__iexact=code)
    )
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    if queryset.exists():
        raise BusinessLogicError(
            "Un département avec ce nom ou ce code existe déjà.",
            code="departement_deja_existe",
        )


def _ensure_single_it_department(
    *,
    est_service_it: bool,
    exclude_pk: int | None = None,
) -> None:
    if not est_service_it:
        return

    queryset = Departement.objects.filter(est_service_it=True)
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    if queryset.exists():
        raise BusinessLogicError(
            "Un seul département peut être identifié comme service informatique.",
            code="service_it_deja_defini",
        )


@transaction.atomic
def creer_departement(
    *,
    nom_departement: str,
    code_departement: str,
    est_service_it: bool = False,
) -> Departement:
    nom = nom_departement.strip()
    code = _clean_code(code_departement)
    if not nom or not code:
        raise BusinessLogicError(
            "Le nom et le code du département sont obligatoires.",
            code="departement_invalide",
        )

    _ensure_unique_departement(nom=nom, code=code)
    _ensure_single_it_department(est_service_it=est_service_it)
    departement = Departement.objects.create(
        nom_departement=nom,
        code_departement=code,
        est_service_it=est_service_it,
    )
    _invalidate_departements_cache()
    return departement


@transaction.atomic
def modifier_departement(
    departement: Departement,
    *,
    nom_departement: str | None = None,
    code_departement: str | None = None,
    est_service_it: bool | None = None,
) -> Departement:
    nom = departement.nom_departement if nom_departement is None else nom_departement.strip()
    code = (
        departement.code_departement
        if code_departement is None
        else _clean_code(code_departement)
    )

    if (
        est_service_it is False
        and departement.est_service_it
        and Employe.objects.filter(
            departement=departement,
            role__in=IT_ROLES,
            est_actif=True,
        ).exists()
    ):
        raise BusinessLogicError(
            "Impossible de retirer le statut IT : des comptes IT actifs y sont rattachés.",
            code="departement_it_avec_comptes",
        )

    _ensure_unique_departement(nom=nom, code=code, exclude_pk=departement.pk)
    if est_service_it:
        _ensure_single_it_department(est_service_it=True, exclude_pk=departement.pk)
    departement.nom_departement = nom
    departement.code_departement = code
    if est_service_it is not None:
        departement.est_service_it = est_service_it
    departement.save()
    _invalidate_departements_cache()
    return departement


def _ensure_unique_email(email: str, *, exclude_pk: int | None = None) -> None:
    queryset = Employe.objects.filter(email__iexact=email)
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    if queryset.exists():
        raise BusinessLogicError(
            "Un compte avec cet email existe déjà.",
            code="email_deja_utilise",
        )


def _ensure_role_exists(role: str) -> None:
    if not RoleMetier.objects.filter(code=role).exists():
        raise BusinessLogicError(
            "Le rôle sélectionné n'existe pas.",
            code="role_inconnu",
        )


def _validate_role_departement(role: str, departement: Departement) -> None:
    _ensure_role_exists(role)
    if role in IT_ROLES and not departement.est_service_it:
        raise BusinessLogicError(
            "Les rôles IT doivent être rattachés au service informatique (RG-01).",
            code="role_it_hors_service_it",
        )


def _assert_peut_accorder(acteur: Employe | None, permissions: Iterable[str]) -> None:
    """Interdit d'accorder ou de gérer des privilèges que l'acteur n'a pas.

    ``acteur=None`` désigne un appel interne de confiance (scripts, tests) ;
    les vues transmettent toujours l'utilisateur connecté.
    """
    if acteur is not None and not set(permissions) <= set(user_permissions(acteur)):
        raise ServiceITRequisError(
            "Vous ne pouvez pas gérer un compte ou un rôle disposant de "
            "privilèges supérieurs aux vôtres.",
            code="privileges_insuffisants",
        )


def _assert_peut_gerer_compte(acteur: Employe | None, employe: Employe) -> None:
    if acteur is None:
        return
    if employe.is_superuser and not acteur.is_superuser:
        raise ServiceITRequisError(
            "Seul un superutilisateur peut gérer un compte superutilisateur.",
            code="compte_superutilisateur_protege",
        )
    # Par rôle et non via user_permissions(), vide pour un compte désactivé.
    _assert_peut_accorder(acteur, permissions_for_role(employe.role))


def _assert_pas_dernier_admin(employe: Employe, message: str) -> None:
    if (
        employe.role == Role.ADMIN_IT
        and employe.est_actif
        and not Employe.objects.filter(role=Role.ADMIN_IT, est_actif=True)
        .exclude(pk=employe.pk)
        .exists()
    ):
        raise BusinessLogicError(message, code="dernier_admin_it")


def _validate_password(password: str, employe: Employe) -> None:
    try:
        validate_password(password, user=employe)
    except DjangoValidationError as exc:
        raise BusinessLogicError(
            " ".join(exc.messages),
            code="mot_de_passe_invalide",
        ) from exc


@transaction.atomic
def creer_employe(
    *,
    email: str,
    password: str,
    nom: str,
    prenom: str,
    departement: Departement,
    role: str = Role.EMPLOYE,
    telephone: str | None = None,
    est_actif: bool = True,
    acteur: Employe | None = None,
) -> Employe:
    if not password:
        raise BusinessLogicError(
            "Le mot de passe est obligatoire.",
            code="mot_de_passe_obligatoire",
        )

    email = email.strip().lower()
    _ensure_unique_email(email)
    _validate_role_departement(role, departement)
    _assert_peut_accorder(acteur, permissions_for_role(role))

    employe = Employe(
        email=email,
        nom=nom.strip(),
        prenom=prenom.strip(),
        telephone=telephone,
        role=role,
        departement=departement,
        est_actif=est_actif,
    )
    _validate_password(password, employe)
    employe.set_password(password)
    employe.save()
    return employe


@transaction.atomic
def modifier_employe(
    employe: Employe,
    *,
    email: str | None = None,
    nom: str | None = None,
    prenom: str | None = None,
    telephone: str | None = None,
    role: str | None = None,
    departement: Departement | None = None,
    acteur: Employe | None = None,
) -> Employe:
    _assert_peut_gerer_compte(acteur, employe)
    if role is not None and role != employe.role:
        _assert_peut_accorder(acteur, permissions_for_role(role))
        _assert_pas_dernier_admin(
            employe,
            "Impossible de retirer le rôle du dernier administrateur IT actif.",
        )
    if email is not None:
        email = email.strip().lower()
        _ensure_unique_email(email, exclude_pk=employe.pk)
        employe.email = email
    if nom is not None:
        employe.nom = nom.strip()
    if prenom is not None:
        employe.prenom = prenom.strip()
    if telephone is not None:
        employe.telephone = telephone
    if role is not None:
        employe.role = role
    if departement is not None:
        employe.departement = departement

    _validate_role_departement(employe.role, employe.departement)
    employe.save()
    return employe


@transaction.atomic
def desactiver_employe(employe: Employe, *, acteur: Employe) -> Employe:
    if employe.pk == acteur.pk:
        raise BusinessLogicError(
            "Vous ne pouvez pas désactiver votre propre compte.",
            code="auto_desactivation_interdite",
        )

    _assert_pas_dernier_admin(
        employe, "Impossible de désactiver le dernier administrateur IT actif."
    )
    _assert_peut_gerer_compte(acteur, employe)

    employe.est_actif = False
    employe.save(update_fields=["est_actif"])
    return employe


@transaction.atomic
def activer_employe(employe: Employe, *, acteur: Employe | None = None) -> Employe:
    _assert_peut_gerer_compte(acteur, employe)
    _validate_role_departement(employe.role, employe.departement)
    employe.est_actif = True
    employe.save(update_fields=["est_actif"])
    return employe


@transaction.atomic
def reinitialiser_mot_de_passe(
    employe: Employe,
    *,
    nouveau_mot_de_passe: str,
    acteur: Employe | None = None,
) -> Employe:
    _assert_peut_gerer_compte(acteur, employe)
    _validate_password(nouveau_mot_de_passe, employe)
    employe.set_password(nouveau_mot_de_passe)
    employe.save(update_fields=["password"])
    return employe


def modifier_profil(employe: Employe, **champs) -> Employe:
    """Met à jour le nom, le prénom ou le téléphone de l'employé connecté."""
    ancien_nom = employe.nom_complet
    for champ, valeur in champs.items():
        setattr(employe, champ, valeur)
    employe.save(update_fields=list(champs))
    if employe.nom_complet != ancien_nom:
        # Le nom figure sur les bons : on garde une trace de son changement.
        # Niveau WARNING, car la production n'écrit pas les messages INFO.
        logger.warning(
            "Employé %s : nom changé de « %s » à « %s ».",
            employe.pk,
            ancien_nom,
            employe.nom_complet,
        )
    return employe


@transaction.atomic
def changer_mot_de_passe(
    employe: Employe,
    *,
    ancien_mot_de_passe: str,
    nouveau_mot_de_passe: str,
) -> Employe:
    if not employe.check_password(ancien_mot_de_passe):
        raise BusinessLogicError(
            "L'ancien mot de passe est incorrect.",
            code="ancien_mot_de_passe_incorrect",
        )

    _validate_password(nouveau_mot_de_passe, employe)
    employe.set_password(nouveau_mot_de_passe)
    employe.save(update_fields=["password"])
    return employe


# ---------------------------------------------------------------------------
# Rôles dynamiques et privilèges
# ---------------------------------------------------------------------------

def _normaliser_permissions(permissions) -> list[str]:
    if permissions is None:
        return []
    if not isinstance(permissions, (list, tuple)):
        raise BusinessLogicError(
            "Les permissions doivent être fournies sous forme de liste.",
            code="permissions_invalides",
        )
    resultat: list[str] = []
    for code in permissions:
        if not isinstance(code, str) or code not in PERMISSIONS_BY_CODE:
            raise BusinessLogicError(
                f"Permission inconnue : {code}.",
                code="permission_inconnue",
            )
        if code == "gerer_roles":
            raise BusinessLogicError(
                "La gestion des rôles est réservée à l'administrateur IT et ne "
                "peut pas être attribuée à un rôle personnalisé.",
                code="permission_non_attribuable",
            )
        if code not in resultat:
            resultat.append(code)
    # Ordre stable du catalogue pour faciliter l'affichage.
    ordre = {item["code"]: index for index, item in enumerate(PERMISSION_CATALOG)}
    resultat.sort(key=lambda code: ordre[code])
    return resultat


def _generate_role_code(libelle: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", (libelle or "").strip()).strip("_").upper()
    # La colonne accepte 50 caractères : on garde 4 places pour un suffixe « _99 ».
    base = base[:46].rstrip("_") or "ROLE_PERSONNALISE"
    code = base
    suffix = 2
    while RoleMetier.objects.filter(code__iexact=code).exists():
        code = f"{base}_{suffix}"
        suffix += 1
    return code


@transaction.atomic
def creer_role(
    *,
    libelle: str,
    description: str = "",
    permissions=None,
    code: str | None = None,
    acteur: Employe | None = None,
) -> RoleMetier:
    libelle = (libelle or "").strip()
    if not libelle:
        raise BusinessLogicError(
            "Le libellé du rôle est obligatoire.",
            code="role_invalide",
        )
    if len(libelle) > 100:
        raise BusinessLogicError(
            "Le libellé du rôle ne peut pas dépasser 100 caractères.",
            code="role_invalide",
        )
    permissions_validees = _normaliser_permissions(permissions)
    _assert_peut_accorder(acteur, permissions_validees)
    if code:
        code = _clean_code(code)
        if not re.fullmatch(r"[A-Z0-9_]{2,50}", code):
            raise BusinessLogicError(
                "Le code du rôle doit contenir uniquement des lettres majuscules, "
                "des chiffres et des underscores (2 à 50 caractères).",
                code="code_role_invalide",
            )
        if RoleMetier.objects.filter(code__iexact=code).exists():
            raise BusinessLogicError(
                "Un rôle avec ce code existe déjà.",
                code="role_deja_existe",
            )
    else:
        code = _generate_role_code(libelle)

    return RoleMetier.objects.create(
        code=code,
        libelle=libelle,
        description=(description or "").strip(),
        est_systeme=False,
        permissions=permissions_validees,
    )


@transaction.atomic
def modifier_role(
    role: RoleMetier,
    *,
    libelle: str | None = None,
    description: str | None = None,
    permissions=None,
    acteur: Employe | None = None,
) -> RoleMetier:
    if role.est_systeme or role.code in SYSTEM_ROLE_CODES:
        identite_modifiee = (
            libelle is not None and libelle.strip() != role.libelle
        ) or (description is not None and description.strip() != role.description)
        if role.code != OPERATEUR_IT or identite_modifiee:
            raise BusinessLogicError(
                "Les rôles système sont protégés : seuls les privilèges de "
                "l'opérateur IT peuvent être modifiés.",
                code="role_systeme_protege",
            )
    _assert_peut_accorder(acteur, role.permissions)
    if libelle is not None:
        libelle = libelle.strip()
        if not libelle:
            raise BusinessLogicError(
                "Le libellé du rôle est obligatoire.",
                code="role_invalide",
            )
        role.libelle = libelle
    if description is not None:
        role.description = description.strip()
    if permissions is not None:
        role.permissions = _normaliser_permissions(permissions)
        _assert_peut_accorder(acteur, role.permissions)
    role.save()
    return role


@transaction.atomic
def supprimer_role(role: RoleMetier) -> None:
    if role.est_systeme or role.code in SYSTEM_ROLE_CODES:
        raise BusinessLogicError(
            "Les rôles système sont protégés et ne peuvent pas être supprimés.",
            code="role_systeme_protege",
        )
    if Employe.objects.filter(role=role.code).exists():
        raise BusinessLogicError(
            "Impossible de supprimer un rôle encore attribué à des employés.",
            code="role_utilise",
        )
    role.delete()


def catalogue_permissions() -> list[dict]:
    return [dict(item) for item in PERMISSION_CATALOG]


def definitions_roles_systeme() -> dict:
    return {
        code: {
            "libelle": definition["libelle"],
            "description": definition["description"],
            "permissions": list(definition["permissions"]),
        }
        for code, definition in SYSTEM_ROLE_DEFINITIONS.items()
    }
