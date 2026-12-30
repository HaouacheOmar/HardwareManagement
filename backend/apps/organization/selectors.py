"""Requêtes de lecture optimisées pour l'organisation."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.core.cache import CacheKeys, get_or_set

from .models import Departement, Employe

# TTL documenté dans IMPLEMENTATION.md §5.6 : liste des départements = 1 h.
DEPARTEMENTS_CACHE_TIMEOUT = 3600


def list_departements(*, search: str | None = None) -> list[dict]:
    """Liste des départements, servie depuis le cache quand c'est possible.

    ``search`` cherche dans le nom et le code. Il y a peu de départements : on
    filtre la liste en cache plutôt que d'interroger la base.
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

    departements = get_or_set(
        CacheKeys.DEPARTEMENTS_ALL,
        load,
        timeout=DEPARTEMENTS_CACHE_TIMEOUT,
    )
    terme = (search or "").strip().lower()
    if not terme:
        return departements
    return [
        departement
        for departement in departements
        if terme in departement["nom_departement"].lower()
        or terme in departement["code_departement"].lower()
    ]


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
