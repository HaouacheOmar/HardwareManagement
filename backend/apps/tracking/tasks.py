"""Tâches asynchrones Celery Beat du suivi d'exploitation."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime

from celery import shared_task
from django.db.models import Count, F, Sum
from django.utils import timezone

from .models import LectureSNMP, ReleveCompteur, RetourConsommable

logger = logging.getLogger(__name__)


def _bornes_mois(annee: int, mois: int) -> tuple[date, date]:
    """Retourne [premier jour du mois, premier jour du mois suivant)."""
    debut = date(annee, mois, 1)
    fin = date(annee + 1, 1, 1) if mois == 12 else date(annee, mois + 1, 1)
    return debut, fin


def _minuit_local(jour: date) -> datetime:
    return timezone.make_aware(datetime(jour.year, jour.month, jour.day))


@shared_task
def generer_rapport_mensuel_compteurs(
    annee: int | None = None, mois: int | None = None
) -> list[dict]:
    """Synthétise la consommation mensuelle par département.

    La consommation est calculée à partir des relevés de compteurs validés sur
    la période, complétée par le décompte des retours et de leurs verdicts.
    """
    aujourd_hui = timezone.localdate()
    annee = annee or aujourd_hui.year
    mois = mois or aujourd_hui.month
    debut_mois, debut_mois_suivant = _bornes_mois(annee, mois)

    rapport: dict[int, dict] = defaultdict(
        lambda: {
            "departement_id": None,
            "departement": None,
            "consommation_compteurs": 0,
            "nb_releves": 0,
            "nb_retours": 0,
            "retours_par_verdict": {},
        }
    )

    releves = (
        ReleveCompteur.objects.filter(
            date_fin_periode__gte=debut_mois,
            date_fin_periode__lt=debut_mois_suivant,
            investissement__departement_actuel__isnull=False,
        )
        .values(
            "investissement__departement_actuel_id",
            "investissement__departement_actuel__nom_departement",
        )
        .annotate(
            consommation=Sum(F("compteur_fin") - F("compteur_debut")),
            nb_releves=Count("id"),
        )
    )

    for ligne in releves:
        departement_id = ligne["investissement__departement_actuel_id"]
        entree = rapport[departement_id]
        entree["departement_id"] = departement_id
        entree["departement"] = ligne[
            "investissement__departement_actuel__nom_departement"
        ]
        entree["consommation_compteurs"] = ligne["consommation"] or 0
        entree["nb_releves"] = ligne["nb_releves"]

    retours = (
        RetourConsommable.objects.filter(
            date_retour__gte=_minuit_local(debut_mois),
            date_retour__lt=_minuit_local(debut_mois_suivant),
        )
        .values(
            "departement_retour_id",
            "departement_retour__nom_departement",
            "verdict_diagnostic",
        )
        .annotate(total=Count("id"))
    )

    for ligne in retours:
        departement_id = ligne["departement_retour_id"]
        entree = rapport[departement_id]
        entree["departement_id"] = departement_id
        entree["departement"] = ligne["departement_retour__nom_departement"]
        entree["nb_retours"] += ligne["total"]
        verdict = ligne["verdict_diagnostic"] or "EN_ATTENTE"
        entree["retours_par_verdict"][verdict] = (
            entree["retours_par_verdict"].get(verdict, 0) + ligne["total"]
        )

    resultat = sorted(
        rapport.values(), key=lambda entree: entree["departement"] or ""
    )
    logger.info(
        "Rapport mensuel des compteurs %02d/%s : %s département(s).",
        mois,
        annee,
        len(resultat),
    )
    return resultat

@shared_task(name="tracking.lire_compteurs_snmp")
def lire_compteurs_snmp() -> dict:
    """Lit par SNMP le compteur de tous les équipements supervisés."""
    from . import snmp

    lectures = snmp.lire_tous_les_compteurs(
        source=LectureSNMP.Source.PLANIFIE
    )
    succes = sum(
        1
        for lecture in lectures
        if lecture.statut == LectureSNMP.Statut.SUCCES
    )
    return {
        "total": len(lectures),
        "succes": succes,
        "echecs": len(lectures) - succes,
    }
