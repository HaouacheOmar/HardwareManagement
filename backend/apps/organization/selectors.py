"""Requêtes de lecture optimisées pour l'organisation."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.core.cache import CacheKeys, get_or_set

from .models import Departement, Employe

# TTL documenté dans IMPLEMENTATION.md §5.6 : liste des départements = 1 h.
DEPARTEMENTS_CACHE_TIMEOUT = 3600


def list_departements() -> list[dict]:
    """Liste des départements, servie depuis Redis quand c'est possible.

    Le cache stocke des dictionnaires sérialisables (jamais des QuerySet) afin
    de rester compatible avec des instances Django stateless.
    """

    def load() -> list[dict]:
        return list(
            Departement.objects.order_by("nom_departement").values(
                "id",
                "nom_departement",
                "code_departement",
                "est_service_it",
            )
        )

    return get_or_set(
        CacheKeys.DEPARTEMENTS_ALL,
        load,
        timeout=DEPARTEMENTS_CACHE_TIMEOUT,
    )


def list_employes(*, search: str | None = None) -> QuerySet[Employe]:
    """Comptes employés visibles dans l'UI (hors superutilisateurs Django)."""

    queryset = (
        Employe.objects.select_related("departement")
        .exclude(is_superuser=True)
        .order_by("nom", "prenom")
    )
    if search:
        queryset = queryset.filter(
            Q(nom__icontains=search)
            | Q(prenom__icontains=search)
            | Q(email__icontains=search)
        )
    return queryset


def get_employe(pk: int) -> Employe:
    return Employe.objects.select_related("departement").get(pk=pk)
