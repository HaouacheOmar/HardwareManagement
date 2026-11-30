"""Accès au cache Redis : clés standardisées et invalidation explicite.

Toute invalidation doit être déclenchée après commit de la transaction SQL
via ``transaction.on_commit`` (voir IMPLEMENTATION.md §5.6).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.core.cache import cache


class CacheKeys:
    """Clés documentées dans IMPLEMENTATION.md §5.6."""

    DEPARTEMENTS_ALL = "org:departements:all"
    TYPES_INVESTISSEMENT_LIST = "catalog:types_inv:list"
    TYPES_CONSOMMABLE_LIST = "catalog:types_cons:list"
    DASHBOARD_IT_SUMMARY = "dashboard:it:summary"

    @staticmethod
    def departement_assets(departement_id: int) -> str:
        return f"catalog:dept:{departement_id}:assets"


# TTL par défaut (secondes), alignés sur le tableau de IMPLEMENTATION.md §5.6.
DEFAULT_TIMEOUT = 900


def get_or_set(key: str, loader: Callable[[], Any], *, timeout: int | None = None) -> Any:
    """Retourne la valeur cachée ou la calcule puis la stocke.

    ``loader`` doit renvoyer des données sérialisables (dict/list), jamais un
    QuerySet : le cache est partagé entre instances Django stateless.
    """

    value = cache.get(key)
    if value is None:
        value = loader()
        cache.set(key, value, timeout=DEFAULT_TIMEOUT if timeout is None else timeout)
    return value


def invalidate(*keys: str) -> None:
    """Supprime une ou plusieurs clés connues."""

    cache.delete_many(list(keys))


def invalidate_prefix(prefix: str) -> None:
    """Supprime toutes les clés d'un domaine (`catalog:dept:12:`, ...).

    `delete_pattern` n'existe qu'avec le backend django-redis ; en cas de
    backend sans support, l'appel est ignoré (dégradation gracieuse).
    """

    delete_pattern = getattr(cache, "delete_pattern", None)
    if delete_pattern is not None:
        delete_pattern(f"{prefix}*")
