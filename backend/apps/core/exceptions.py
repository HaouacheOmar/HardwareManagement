"""Hiérarchie d'exceptions métier et gestionnaire DRF uniforme.

Les services lèvent des exceptions métier ; le handler les traduit en
réponses JSON stables ``{"detail": str, "code": str}`` (voir IMPLEMENTATION.md §4.1).
"""

from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


class BusinessLogicError(Exception):
    """Erreur métier prévisible, indépendante de la couche HTTP."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    default_code: str = "business_logic_error"
    default_message: str = "La règle métier n'a pas pu être respectée."

    def __init__(self, message: str | None = None, *, code: str | None = None) -> None:
        self.message = message or self.default_message
        self.code = code or self.default_code
        super().__init__(self.message)


class StockInsuffisantError(BusinessLogicError):
    """Stock global ou unités physiques insuffisants pour le mouvement."""

    status_code = status.HTTP_409_CONFLICT
    default_code = "stock_insuffisant"
    default_message = "Le stock disponible est insuffisant pour satisfaire la demande."


class TransitionStatutInvalideError(BusinessLogicError):
    """Transition de statut interdite par le cycle de vie de l'entité."""

    status_code = status.HTTP_409_CONFLICT
    default_code = "transition_statut_invalide"
    default_message = "Cette transition de statut n'est pas autorisée."


class ServiceITRequisError(BusinessLogicError):
    """Opération réservée à un émetteur du service Informatique (RG-01)."""

    status_code = status.HTTP_403_FORBIDDEN
    default_code = "service_it_requis"
    default_message = "Seul le service Informatique peut effectuer cette opération."


class AuthentificationError(BusinessLogicError):
    """Identifiants invalides ou compte désactivé (UC-01)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = "authentification_echouee"
    default_message = "Authentification impossible."


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """Gestionnaire DRF global : normalise toutes les erreurs en JSON."""

    if isinstance(exc, BusinessLogicError):
        return Response(
            {"detail": exc.message, "code": exc.code},
            status=exc.status_code,
        )

    response = exception_handler(exc, context)
    if response is None:
        return None

    # Les erreurs "simples" de DRF (401/403/404/405...) deviennent
    # {"detail": ..., "code": ...} ; les erreurs de validation par champ
    # restent dans leur format natif pour rester exploitables par le front.
    data = response.data
    if isinstance(data, dict) and set(data) == {"detail"}:
        detail = data["detail"]
        if isinstance(detail, (list, tuple)) and len(detail) == 1:
            detail = detail[0]
        response.data = {
            "detail": str(detail),
            "code": getattr(detail, "code", None) or getattr(exc, "default_code", "error"),
        }

    return response
