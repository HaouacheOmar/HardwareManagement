"""Petits outils partagés par les vues REST de toutes les applications."""

from __future__ import annotations

from django.http import Http404
from drf_spectacular.utils import OpenApiParameter
from rest_framework.exceptions import ValidationError

# Paramètres de période, documentés de la même façon sur toutes les listes.
DATE_RANGE_PARAMETERS = [
    OpenApiParameter(
        name="date_debut",
        type=str,
        required=False,
        description="Borne inférieure inclusive (AAAA-MM-JJ).",
    ),
    OpenApiParameter(
        name="date_fin",
        type=str,
        required=False,
        description="Borne supérieure inclusive (AAAA-MM-JJ).",
    ),
]


def parse_int_param(value: str | None, param_name: str) -> int | None:
    """Lit un entier dans l'URL ; renvoie une erreur 400 s'il est invalide."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            {param_name: f"Le paramètre '{param_name}' doit être un entier valide."}
        ) from exc


def parse_bool_param(value: str | None) -> bool | None:
    """Lit un booléen dans l'URL ; renvoie une erreur 400 s'il est invalide."""
    if value is None or value == "":
        return None
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes", "oui"):
        return True
    if normalized in ("false", "0", "no", "non"):
        return False
    raise ValidationError({"detail": f"Valeur booléenne invalide : '{value}'."})


def get_or_404(instance, message: str):
    """Renvoie l'objet, ou une erreur 404 si le selector n'a rien trouvé."""
    if instance is None:
        raise Http404(message)
    return instance
