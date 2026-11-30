"""Écritures transactionnelles du domaine organisation.

Toute règle métier (unicité, cohérence rôle/département, dernier admin actif)
est appliquée ici, jamais dans les vues.
"""

from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q

from apps.core.cache import CacheKeys, invalidate
from apps.core.exceptions import BusinessLogicError

from .models import Departement, Employe, Role

IT_ROLES = (Role.ADMIN_IT, Role.GESTIONNAIRE_STOCK)


def _invalidate_departements_cache() -> None:
    transaction.on_commit(lambda: invalidate(CacheKeys.DEPARTEMENTS_ALL))


def _clean_code(code: str) -> str:
    return code.strip().upper()


# ---------------------------------------------------------------------------
# Départements
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Employés
# ---------------------------------------------------------------------------


def _ensure_unique_email(email: str, *, exclude_pk: int | None = None) -> None:
    queryset = Employe.objects.filter(email__iexact=email)
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    if queryset.exists():
        raise BusinessLogicError(
            "Un compte avec cet email existe déjà.",
            code="email_deja_utilise",
        )


def _validate_role_departement(role: str, departement: Departement) -> None:
    if role in IT_ROLES and not departement.est_service_it:
        raise BusinessLogicError(
            "Les rôles IT doivent être rattachés au service informatique (RG-01).",
            code="role_it_hors_service_it",
        )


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
) -> Employe:
    if not password:
        raise BusinessLogicError(
            "Le mot de passe est obligatoire.",
            code="mot_de_passe_obligatoire",
        )

    email = email.strip().lower()
    _ensure_unique_email(email)
    _validate_role_departement(role, departement)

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
) -> Employe:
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

    if employe.role == Role.ADMIN_IT and not (
        Employe.objects.filter(role=Role.ADMIN_IT, est_actif=True)
        .exclude(pk=employe.pk)
        .exists()
    ):
        raise BusinessLogicError(
            "Impossible de désactiver le dernier administrateur IT actif.",
            code="dernier_admin_it",
        )

    employe.est_actif = False
    employe.save(update_fields=["est_actif"])
    return employe


@transaction.atomic
def activer_employe(employe: Employe) -> Employe:
    _validate_role_departement(employe.role, employe.departement)
    employe.est_actif = True
    employe.save(update_fields=["est_actif"])
    return employe


@transaction.atomic
def reinitialiser_mot_de_passe(employe: Employe, *, nouveau_mot_de_passe: str) -> Employe:
    _validate_password(nouveau_mot_de_passe, employe)
    employe.set_password(nouveau_mot_de_passe)
    employe.save(update_fields=["password"])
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
