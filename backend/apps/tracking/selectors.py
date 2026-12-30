"""Requêtes de lecture optimisées du suivi d'exploitation.

Le service informatique voit l'ensemble de l'historique ; un département ne
voit que les installations/relevés de ses équipements et ses propres retours.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.db.models import Prefetch, QuerySet
from django.utils import timezone

from apps.organization.models import Employe

from .models import InstallationConsommable, ReleveCompteur, RetourConsommable


def _is_it_department(user: Employe) -> bool:
    departement = getattr(user, "departement", None)
    return bool(departement and departement.est_service_it)


def _local_day_start(day: date) -> datetime:
    """Minuit local (fuseau actif) pour une date donnée."""
    return timezone.make_aware(datetime.combine(day, time.min))


def _filter_datetime_by_local_dates(
    queryset: QuerySet,
    field_name: str,
    date_debut: date | None,
    date_fin: date | None,
) -> QuerySet:
    """Filtre un champ datetime sur une plage de jours locaux inclusive.

    Utilise des bornes ``>= début`` et ``< lendemain`` afin de rester
    indexable sur SQL Server (pas de conversion ``__date`` sur la colonne).
    """
    if date_debut is not None:
        queryset = queryset.filter(
            **{f"{field_name}__gte": _local_day_start(date_debut)}
        )
    if date_fin is not None:
        queryset = queryset.filter(
            **{
                f"{field_name}__lt": _local_day_start(
                    date_fin + timedelta(days=1)
                )
            }
        )
    return queryset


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
    if not _is_it_department(user):
        qs = qs.filter(investissement__departement_actuel_id=user.departement_id)
    if actives_only:
        qs = qs.filter(date_retrait__isnull=True)
    return _filter_datetime_by_local_dates(
        qs, "date_installation", date_debut, date_fin
    )


def get_installation_by_id(
    *, installation_id: int, user: Employe
) -> InstallationConsommable | None:
    return get_installations_for_user(user=user).filter(pk=installation_id).first()


def list_installations_actives(
    *,
    user: Employe,
    investissement_id: int | None = None,
) -> QuerySet[InstallationConsommable]:
    """Installations en cours (consommable encore monté sur l'équipement)."""
    qs = get_installations_for_user(user=user, actives_only=True)
    if investissement_id is not None:
        qs = qs.filter(investissement_id=investissement_id)
    return qs


def get_historique_installations(
    *, consommable_id: int
) -> QuerySet[InstallationConsommable]:
    """Toutes les poses/retraits d'une pièce physique donnée."""
    return _base_installation_queryset().filter(consommable_id=consommable_id)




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
    if not _is_it_department(user):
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


def get_releves_for_investissement(
    *, investissement_id: int, user: Employe
) -> QuerySet[ReleveCompteur]:
    """Évolution des relevés d'un équipement précis."""
    return get_releves_for_user(user=user).filter(
        investissement_id=investissement_id
    )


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
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[RetourConsommable]:
    """Dossiers de retour visibles par l'utilisateur."""
    qs = _base_retour_queryset()
    if not _is_it_department(user):
        qs = qs.filter(departement_retour_id=user.departement_id)
    return _filter_datetime_by_local_dates(
        qs, "date_retour", date_debut, date_fin
    )


def get_retour_by_id(
    *, retour_id: int, user: Employe
) -> RetourConsommable | None:
    return get_retours_for_user(user=user).filter(pk=retour_id).first()


def list_retours_en_attente(*, user: Employe) -> QuerySet[RetourConsommable]:
    """Dossiers en attente de diagnostic, réservés au service informatique."""
    qs = get_retours_for_user(user=user).filter(verdict_diagnostic__isnull=True)
    if not _is_it_department(user):
        return qs.none()
    return qs


def get_retours_par_departement(
    *, departement_id: int
) -> QuerySet[RetourConsommable]:
    """Tous les retours d'un département, pour les rapports de consommation."""
    return _base_retour_queryset().filter(departement_retour_id=departement_id)
