"""Requêtes de lecture optimisées du suivi d'exploitation.

Le service informatique voit l'ensemble de l'historique ; un département ne
voit que les installations/relevés de ses équipements et ses propres retours.
"""

from __future__ import annotations

from datetime import date

from django.db.models import Prefetch, QuerySet

from apps.core.date_filters import filter_by_date_range
from apps.organization.models import Employe

from .models import InstallationConsommable, ReleveCompteur, RetourConsommable


def _base_installation_queryset() -> QuerySet[InstallationConsommable]:
    return InstallationConsommable.objects.select_related(
        "consommable__type_consommable",
        "investissement__type_investissement",
    ).order_by("-date_installation", "-id")


def get_installations_for_user(
    *,
    user: Employe,
    actives_only: bool = False,
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[InstallationConsommable]:
    """Historique d'installation visible par l'utilisateur."""
    qs = _base_installation_queryset()
    if not user.est_du_service_it:
        qs = qs.filter(investissement__departement_actuel_id=user.departement_id)
    if actives_only:
        qs = qs.filter(date_retrait__isnull=True)
    return filter_by_date_range(
        qs, "date_installation", date_debut, date_fin
    )


def get_installation_by_id(
    *, installation_id: int, user: Employe
) -> InstallationConsommable | None:
    return get_installations_for_user(user=user).filter(pk=installation_id).first()


def _base_releve_queryset() -> QuerySet[ReleveCompteur]:
    return ReleveCompteur.objects.select_related(
        "investissement__type_investissement",
    ).order_by("-date_fin_periode", "-id")


def get_releves_for_user(
    *,
    user: Employe,
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[ReleveCompteur]:
    """Historique des relevés de compteurs visible par l'utilisateur.

    La plage filtre les relevés dont la période chevauche l'intervalle demandé.
    """
    qs = _base_releve_queryset()
    if not user.est_du_service_it:
        qs = qs.filter(investissement__departement_actuel_id=user.departement_id)
    if date_debut is not None:
        qs = qs.filter(date_fin_periode__gte=date_debut)
    if date_fin is not None:
        qs = qs.filter(date_debut_periode__lte=date_fin)
    return qs


def get_releve_by_id(
    *, releve_id: int, user: Employe
) -> ReleveCompteur | None:
    return get_releves_for_user(user=user).filter(pk=releve_id).first()


def _base_retour_queryset() -> QuerySet[RetourConsommable]:
    return (
        RetourConsommable.objects.select_related(
            "type_consommable",
            "consommable__type_consommable",
            "departement_retour",
            "employe_it",
        )
        .prefetch_related(
            Prefetch(
                "consommable__installations",
                queryset=InstallationConsommable.objects.filter(
                    date_retrait__isnull=True
                )
                .select_related("investissement__type_investissement")
                .order_by("-date_installation", "-id"),
                to_attr="installations_actives_prefetched",
            )
        )
        .order_by("-date_retour", "-id")
    )


def get_retours_for_user(
    *,
    user: Employe,
    traite: bool | None = None,
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[RetourConsommable]:
    """Dossiers de retour visibles par l'utilisateur.

    ``traite`` garde les dossiers déjà diagnostiqués (vrai) ou en attente (faux).
    """
    qs = _base_retour_queryset()
    if traite is not None:
        qs = qs.filter(verdict_diagnostic__isnull=not traite)
    if not user.est_du_service_it:
        qs = qs.filter(departement_retour_id=user.departement_id)
    return filter_by_date_range(
        qs, "date_retour", date_debut, date_fin
    )


def get_retour_by_id(
    *, retour_id: int, user: Employe
) -> RetourConsommable | None:
    return get_retours_for_user(user=user).filter(pk=retour_id).first()
