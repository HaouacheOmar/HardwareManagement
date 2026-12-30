"""Requêtes de lecture optimisées de l'historique des mouvements.

Chaque fonction applique le cloisonnement par département : le service
informatique voit tout, un autre département ne voit que les mouvements dont
il est émetteur ou destinataire.
"""

from __future__ import annotations

from datetime import date

from django.db.models import Prefetch, Q, QuerySet

from apps.catalog.models import Consommable, Investissement
from apps.core.date_filters import filter_by_date_range
from apps.organization.models import Employe

from .models import (
    Affectation,
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)


def _is_it_department(user: Employe) -> bool:
    departement = getattr(user, "departement", None)
    return bool(departement and departement.est_service_it)


def _visible_departments_filter(user: Employe) -> Q:
    """Clause de visibilité : IT = tout, sinon uniquement le département bénéficiaire.

    Les mouvements sont émis par le service IT : un département ne voit donc que
    les bons dont il est destinataire (équipements affectés / consommables dotés).
    """
    if _is_it_department(user):
        return Q()
    return Q(dept_destinataire_id=user.departement_id)



def get_approvisionnements_for_user(
    *,
    user: Employe,
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[Approvisionnement]:
    """Historique des entrées en stock, réservé au service informatique."""
    qs = Approvisionnement.objects.select_related(
        "employe_operateur",
        "type_investissement",
        "type_consommable",
    ).order_by("-date_mouvement", "-id")

    if not _is_it_department(user):
        return qs.none()
    return filter_by_date_range(qs, "date_mouvement", date_debut, date_fin)


def get_approvisionnement_by_id(
    *, approvisionnement_id: int, user: Employe
) -> Approvisionnement | None:
    return get_approvisionnements_for_user(user=user).filter(
        pk=approvisionnement_id
    ).first()



def _lignes_affectation_queryset() -> QuerySet[LigneAffectation]:
    return LigneAffectation.objects.select_related(
        "investissement__type_investissement",
        "investissement__departement_actuel",
    )


def _base_affectation_queryset() -> QuerySet[Affectation]:
    return Affectation.objects.select_related(
        "dept_source",
        "dept_destinataire",
        "employe_operateur",
    ).prefetch_related(
        Prefetch("lignes", queryset=_lignes_affectation_queryset()),
    )


def get_affectations_for_user(
    *,
    user: Employe,
    date_debut: date | None = None,
    date_fin: date | None = None,
    departement_id: int | None = None,
) -> QuerySet[Affectation]:
    """Bons d'affectation visibles par l'utilisateur, sans requête N+1.

    ``departement_id`` filtre sur le département bénéficiaire (destinataire).
    """
    qs = _base_affectation_queryset().filter(_visible_departments_filter(user))
    if departement_id is not None:
        qs = qs.filter(dept_destinataire_id=departement_id)
    return filter_by_date_range(
        qs.order_by("-date_affectation", "-id"),
        "date_affectation",
        date_debut,
        date_fin,
    )


def get_affectation_by_id(
    *, affectation_id: int, user: Employe
) -> Affectation | None:
    return get_affectations_for_user(user=user).filter(pk=affectation_id).first()


def affectation_exists_for_user(
    *, affectation_id: int, user: Employe
) -> bool:
    return (
        Affectation.objects.filter(pk=affectation_id)
        .filter(_visible_departments_filter(user))
        .exists()
    )




def _lignes_dotation_queryset() -> QuerySet[LigneDotation]:
    return LigneDotation.objects.select_related("type_consommable")


def _attributions_dotation_queryset() -> QuerySet[AttributionConsommable]:
    return AttributionConsommable.objects.select_related(
        "consommable__type_consommable"
    )


def _base_dotation_queryset() -> QuerySet[Dotation]:
    return Dotation.objects.select_related(
        "dept_source",
        "dept_destinataire",
        "employe_operateur",
    ).prefetch_related(
        Prefetch("lignes", queryset=_lignes_dotation_queryset()),
        Prefetch("attributions", queryset=_attributions_dotation_queryset()),
    )


def get_dotations_for_user(
    *,
    user: Employe,
    date_debut: date | None = None,
    date_fin: date | None = None,
    departement_id: int | None = None,
) -> QuerySet[Dotation]:
    """Bons de dotation visibles par l'utilisateur, sans requête N+1.

    ``departement_id`` filtre sur le département bénéficiaire (destinataire).
    """
    qs = _base_dotation_queryset().filter(_visible_departments_filter(user))
    if departement_id is not None:
        qs = qs.filter(dept_destinataire_id=departement_id)
    return filter_by_date_range(
        qs.order_by("-date_dotation", "-id"),
        "date_dotation",
        date_debut,
        date_fin,
    )


def get_dotation_by_id(*, dotation_id: int, user: Employe) -> Dotation | None:
    return get_dotations_for_user(user=user).filter(pk=dotation_id).first()


def dotation_exists_for_user(*, dotation_id: int, user: Employe) -> bool:
    return (
        Dotation.objects.filter(pk=dotation_id)
        .filter(_visible_departments_filter(user))
        .exists()
    )



def list_investissements_disponibles(
    *, type_investissement_id: int | None = None
) -> QuerySet[Investissement]:
    """Appareils physiques en stock, éventuellement filtrés par modèle."""
    qs = Investissement.objects.select_related("type_investissement").filter(
        statut=Investissement.Statut.EN_STOCK
    )
    if type_investissement_id is not None:
        qs = qs.filter(type_investissement_id=type_investissement_id)
    return qs.order_by("code_inventaire")


def list_consommables_disponibles(
    *, type_consommable_id: int | None = None
) -> QuerySet[Consommable]:
    """Pièces physiques de consommables encore en stock."""
    qs = Consommable.objects.select_related("type_consommable").filter(
        statut=Consommable.Statut.EN_STOCK
    )
    if type_consommable_id is not None:
        qs = qs.filter(type_consommable_id=type_consommable_id)
    return qs.order_by("type_consommable_id", "code_barre_lot")
