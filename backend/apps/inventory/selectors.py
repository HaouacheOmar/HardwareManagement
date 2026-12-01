"""Requêtes de lecture optimisées de l'historique des mouvements.

Chaque fonction applique le cloisonnement par département : le service
informatique voit tout, un autre département ne voit que les mouvements dont
il est émetteur ou destinataire.
"""

from __future__ import annotations

from django.db.models import Prefetch, Q, QuerySet

from apps.catalog.models import Consommable, Investissement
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
    """Clause de visibilité : IT = tout, sinon émetteur ou destinataire."""
    if _is_it_department(user):
        return Q()
    return Q(dept_source_id=user.departement_id) | Q(
        dept_destinataire_id=user.departement_id
    )


# ---------------------------------------------------------------------------
# Approvisionnements
# ---------------------------------------------------------------------------


def get_approvisionnements_for_user(*, user: Employe) -> QuerySet[Approvisionnement]:
    """Historique des entrées en stock, réservé au service informatique."""
    qs = Approvisionnement.objects.select_related(
        "employe_operateur",
        "type_investissement",
        "type_consommable",
    ).order_by("-date_mouvement", "-id")

    if not _is_it_department(user):
        return qs.none()
    return qs


def get_approvisionnement_by_id(
    *, approvisionnement_id: int, user: Employe
) -> Approvisionnement | None:
    return get_approvisionnements_for_user(user=user).filter(
        pk=approvisionnement_id
    ).first()


# ---------------------------------------------------------------------------
# Affectations
# ---------------------------------------------------------------------------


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
        "employe_transmetteur",
    ).prefetch_related(
        Prefetch("lignes", queryset=_lignes_affectation_queryset()),
    )


def get_affectations_for_user(*, user: Employe) -> QuerySet[Affectation]:
    """Bons d'affectation visibles par l'utilisateur, sans requête N+1."""
    return (
        _base_affectation_queryset()
        .filter(_visible_departments_filter(user))
        .order_by("-date_affectation", "-id")
    )


def get_affectation_by_id(
    *, affectation_id: int, user: Employe
) -> Affectation | None:
    return get_affectations_for_user(user=user).filter(pk=affectation_id).first()


# ---------------------------------------------------------------------------
# Dotations
# ---------------------------------------------------------------------------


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
        "employe_transmetteur",
    ).prefetch_related(
        Prefetch("lignes", queryset=_lignes_dotation_queryset()),
        Prefetch("attributions", queryset=_attributions_dotation_queryset()),
    )


def get_dotations_for_user(*, user: Employe) -> QuerySet[Dotation]:
    """Bons de dotation visibles par l'utilisateur, sans requête N+1."""
    return (
        _base_dotation_queryset()
        .filter(_visible_departments_filter(user))
        .order_by("-date_dotation", "-id")
    )


def get_dotation_by_id(*, dotation_id: int, user: Employe) -> Dotation | None:
    return get_dotations_for_user(user=user).filter(pk=dotation_id).first()


# ---------------------------------------------------------------------------
# Stock disponible pour la préparation d'un mouvement
# ---------------------------------------------------------------------------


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
