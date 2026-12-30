"""Contrôles de droits et outils partagés par les services du suivi."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError

from apps.catalog.models import Consommable
from apps.catalog.services import (
    change_consommable_statut,
    update_investissement_compteur,
)
from apps.core.exceptions import BusinessLogicError, ServiceITRequisError
from apps.organization.models import Employe
from apps.organization.rbac import user_can_handle_snmp_mismatch, user_has_permission


def _assert_it_operator(operateur_it: Employe) -> None:
    """Vérifie que l'opérateur est un compte IT actif disposant d'un privilège suivi/stock."""
    if not (
        user_has_permission(operateur_it, "gerer_suivi", require_it=True)
        or user_has_permission(operateur_it, "gerer_stock", require_it=True)
    ):
        raise ServiceITRequisError(
            "L'opérateur doit être un compte actif du service informatique "
            "autorisé à gérer le suivi ou le stock."
        )


def _assert_peut_corriger_snmp(operateur: Employe) -> None:
    """Corrections SNMP réservées à ADMIN_IT et Opérateur IT du service IT."""
    if not user_can_handle_snmp_mismatch(operateur):
        raise ServiceITRequisError(
            "Les corrections SNMP sont réservées à l'administrateur IT et à "
            "l'opérateur IT du service informatique.",
            code="correction_snmp_non_autorisee",
        )


def _assert_operateur_peut_agir(
    operateur: Employe, *, departement_id: int | None
) -> None:
    """Autorise l'opérateur IT, ou un employé sur son département.

    Le service informatique conserve l'exclusivité des opérations de stock ;
    un employé ne peut agir que sur les actifs de son propre département.
    """
    if not getattr(operateur, "est_actif", False):
        raise ServiceITRequisError(
            "L'opérateur doit être un compte employé actif."
        )

    departement = getattr(operateur, "departement", None)
    if departement and departement.est_service_it:
        if not (
            user_has_permission(operateur, "gerer_stock", require_it=True)
            or user_has_permission(operateur, "gerer_suivi", require_it=True)
        ):
            raise ServiceITRequisError(
                "Cette action est réservée aux comptes IT autorisés à gérer "
                "le stock ou le suivi d'exploitation."
            )
        return

    if departement_id is None or operateur.departement_id != departement_id:
        raise BusinessLogicError(
            "Vous ne pouvez agir que sur les équipements et consommables de "
            "votre département.",
            code="departement_incompatible",
        )


def _assert_declarant(declarant: Employe) -> None:
    if not getattr(declarant, "est_actif", False) or not getattr(
        declarant, "departement_id", None
    ):
        raise BusinessLogicError(
            "Le déclarant doit être un compte employé actif rattaché à un département.",
            code="declarant_invalide",
        )


def _catalog_error(exc: DjangoValidationError) -> BusinessLogicError:
    message = exc.messages[0] if exc.messages else str(exc)
    return BusinessLogicError(message, code="catalogue_invalide")


def _change_consommable_statut(
    *, consommable: Consommable, new_statut: str
) -> Consommable:
    try:
        return change_consommable_statut(
            consommable=consommable,
            new_statut=new_statut,
        )
    except DjangoValidationError as exc:
        raise _catalog_error(exc) from exc


def _attribution_active(consommable: Consommable):
    """Dotation en cours de la pièce, qui dit quel département la détient."""
    return (
        consommable.attributions.filter(est_active=True)
        .select_related("dotation__dept_destinataire")
        .first()
    )


def _relever_compteur(*, investissement_id: int, compteur: int) -> None:
    """Met à jour le compteur de l'équipement, qui ne diminue jamais (RG-03)."""
    try:
        update_investissement_compteur(
            investissement_id=investissement_id, nouveau_compteur=compteur
        )
    except DjangoValidationError as exc:
        raise BusinessLogicError(
            f"{exc.messages[0]} (RG-03)", code="compteur_incoherent"
        ) from exc
