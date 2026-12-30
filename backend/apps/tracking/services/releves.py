"""Relevés de compteurs, saisis à la main ou lus par SNMP."""

from __future__ import annotations

from django.db import transaction

from apps.catalog.models import Investissement
from apps.catalog.services import (
    invalidate_types_consommable_cache,
)
from apps.core.exceptions import BusinessLogicError
from apps.organization.models import Employe

from .. import snmp
from ..models import LectureSNMP, ReleveCompteur
from ._commun import _assert_operateur_peut_agir, _relever_compteur


def _valider_saisie_releve(
    date_debut_periode, date_fin_periode, compteur_debut: int, compteur_fin: int
) -> None:
    """Vérifie que la période et les compteurs saisis sont cohérents entre eux."""
    if date_debut_periode is None or date_fin_periode is None:
        raise BusinessLogicError(
            "Les dates de début et de fin de période sont obligatoires.",
            code="periode_invalide",
        )
    if date_fin_periode < date_debut_periode:
        raise BusinessLogicError(
            "La date de fin de période doit être postérieure ou égale à la "
            "date de début.",
            code="periode_invalide",
        )
    if compteur_debut is None or compteur_fin is None or compteur_debut < 0:
        raise BusinessLogicError(
            "Les compteurs doivent être positifs ou nuls.",
            code="compteur_invalide",
        )
    if compteur_fin < compteur_debut:
        raise BusinessLogicError(
            "Le compteur de fin doit être supérieur ou égal au compteur de début.",
            code="compteur_incoherent",
        )


def _valider_lecture_snmp(
    lecture: LectureSNMP, investissement: Investissement, compteur_fin: int
) -> None:
    """Vérifie que la lecture SNMP jointe justifie bien le compteur saisi."""
    if lecture.investissement_id != investissement.pk:
        raise BusinessLogicError(
            "La lecture SNMP ne concerne pas cet équipement.",
            code="lecture_snmp_incoherente",
        )
    if lecture.statut != LectureSNMP.Statut.SUCCES or lecture.compteur is None:
        raise BusinessLogicError(
            "La lecture SNMP sélectionnée n'a pas abouti.",
            code="lecture_snmp_invalide",
        )
    if lecture.compteur != compteur_fin:
        raise BusinessLogicError(
            f"Le compteur de fin ({compteur_fin}) ne correspond pas à la "
            f"lecture SNMP ({lecture.compteur}).",
            code="compteur_incoherent",
        )


@transaction.atomic
def enregistrer_releve_compteur(
    *,
    operateur_it: Employe,
    investissement: Investissement,
    date_debut_periode,
    date_fin_periode,
    compteur_debut: int,
    compteur_fin: int,
    lecture_snmp: LectureSNMP | None = None,
) -> ReleveCompteur:
    """Enregistre un relevé périodique et met à jour le compteur de l'équipement.

    L'opérateur est un membre du service IT ou un employé du département
    auquel l'équipement est affecté.
    """
    _valider_saisie_releve(
        date_debut_periode, date_fin_periode, compteur_debut, compteur_fin
    )

    locked = (
        Investissement.objects.select_for_update()
        .select_related("type_investissement")
        .get(pk=investissement.pk)
    )

    _assert_operateur_peut_agir(
        operateur_it, departement_id=locked.departement_actuel_id
    )

    if (
        locked.compteur_actuel is not None
        and compteur_debut < locked.compteur_actuel
    ):
        raise BusinessLogicError(
            f"Le compteur de début ({compteur_debut}) ne peut pas être "
            f"inférieur au dernier compteur validé ({locked.compteur_actuel}) "
            "(RG-03).",
            code="compteur_incoherent",
        )

    # Le compteur de la fiche fait foi : l'administrateur a pu le corriger après
    # un relevé mal saisi. Sans lui, on se fie au dernier relevé.
    dernier = None
    if locked.compteur_actuel is None:
        dernier = (
            ReleveCompteur.objects.filter(investissement=locked)
            .order_by("-date_fin_periode", "-id")
            .first()
        )
    if dernier is not None and compteur_debut < dernier.compteur_fin:
        raise BusinessLogicError(
            f"Le compteur de début ({compteur_debut}) ne peut pas être "
            f"inférieur au dernier relevé ({dernier.compteur_fin}) (RG-03).",
            code="compteur_incoherent",
        )

    source = ReleveCompteur.Source.MANUEL
    if lecture_snmp is not None:
        _valider_lecture_snmp(lecture_snmp, locked, compteur_fin)
        source = ReleveCompteur.Source.SNMP

    releve = ReleveCompteur.objects.create(
        investissement=locked,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        compteur_debut=compteur_debut,
        compteur_fin=compteur_fin,
        source=source,
        lecture_snmp=lecture_snmp,
    )

    _relever_compteur(investissement_id=locked.pk, compteur=compteur_fin)

    transaction.on_commit(invalidate_types_consommable_cache)
    return releve


def lire_compteur_snmp(
    *, operateur: Employe, investissement: Investissement
) -> LectureSNMP:
    """Interroge le compteur d'un équipement par SNMP.

    La lecture est toujours journalisée, y compris en cas d'échec. Les droits
    sont ceux du relevé : opérateur IT ou employé du département
    détenteur.
    """
    locked = (
        Investissement.objects.select_related("type_investissement")
        .only(
            "id",
            "departement_actuel_id",
            "adresse_ip",
            "snmp_actif",
            "snmp_version",
            "snmp_community",
            "snmp_oid_compteur",
            "snmp_port",
            "numero_serie",
            "code_inventaire",
            "statut",
            "compteur_actuel",
            "type_investissement__id",
            "type_investissement__designation",
            "type_investissement__categorie",
            "type_investissement__marque",
            "type_investissement__reference",
            "type_investissement__unite_compteur",
        )
        .get(pk=investissement.pk)
    )
    _assert_operateur_peut_agir(
        operateur, departement_id=locked.departement_actuel_id
    )

    return snmp.lire_compteur(investissement=locked)


def derniere_lecture_snmp_pour_investissement_id(
    *, operateur: Employe, investissement_id: int
) -> LectureSNMP | None:
    """Dernière lecture SNMP réussie, chargée en une requête minimale."""
    locked = (
        Investissement.objects.select_related("type_investissement")
        .only(
            "id",
            "departement_actuel_id",
            "code_inventaire",
            "numero_serie",
            "statut",
            "compteur_actuel",
            "snmp_actif",
            "type_investissement__id",
            "type_investissement__designation",
            "type_investissement__categorie",
            "type_investissement__marque",
            "type_investissement__reference",
            "type_investissement__unite_compteur",
        )
        .get(pk=investissement_id)
    )
    _assert_operateur_peut_agir(
        operateur, departement_id=locked.departement_actuel_id
    )

    lecture = snmp.derniere_lecture_reussie(investissement=locked)
    if lecture is not None:
        lecture.investissement = locked
    return lecture
