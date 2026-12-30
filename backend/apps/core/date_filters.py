"""Filtrage des listes REST par plage de dates.

Les paramètres d'API sont ``date_debut`` et ``date_fin`` au format
``AAAA-MM-JJ``. Les bornes sont inclusives et peuvent être fournies
séparément. Les dates invalides (format ou ordre) renvoient une erreur 400
normalisée par le gestionnaire DRF.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db.models import QuerySet
from django.utils.dateparse import parse_date

from apps.core.exceptions import BusinessLogicError


def _parse_date(value: Any, param_name: str) -> date | None:
    if value is None or value == "":
        return None
    try:
        parsed = parse_date(str(value))
    except ValueError:
        parsed = None
    if parsed is None:
        raise BusinessLogicError(
            f"Le paramètre « {param_name} » doit être une date au format AAAA-MM-JJ.",
            code="date_invalide",
        )
    return parsed


def parse_date_range(
    query_params: Any,
    *,
    debut_param: str = "date_debut",
    fin_param: str = "date_fin",
) -> tuple[date | None, date | None]:
    """Lit et valide une plage de dates depuis les query params."""
    date_debut = _parse_date(query_params.get(debut_param), debut_param)
    date_fin = _parse_date(query_params.get(fin_param), fin_param)
    if date_debut is not None and date_fin is not None and date_debut > date_fin:
        raise BusinessLogicError(
            "La date de début ne peut pas être postérieure à la date de fin.",
            code="periode_invalide",
        )
    return date_debut, date_fin


def filter_by_date_range(
    queryset: QuerySet,
    field_name: str,
    date_debut: date | None,
    date_fin: date | None,
    *,
    datetime_field: bool = True,
) -> QuerySet:
    """Applique une plage inclusive sur un champ date ou datetime."""
    lookup = f"{field_name}__date" if datetime_field else field_name
    if date_debut is not None:
        queryset = queryset.filter(**{f"{lookup}__gte": date_debut})
    if date_fin is not None:
        queryset = queryset.filter(**{f"{lookup}__lte": date_fin})
    return queryset
