"""Hiérarchie d'exceptions métier et gestionnaire DRF uniforme.

Les services lèvent des exceptions métier ; le handler les traduit en
réponses JSON stables ``{"detail": str, "code": str}`` (voir IMPLEMENTATION.md §4.1).
Chaque échec est également journalisé dans ``backend/logs`` pour les développeurs.
"""

from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.exceptions import Throttled
from rest_framework.response import Response
from rest_framework.views import exception_handler

from .error_logging import log_failed_operation


def format_delay(seconds: int) -> str:
    """Formate une durée d'attente lisible en français."""
    seconds = max(1, int(seconds))
    if seconds >= 60:
        minutes = (seconds + 59) // 60
        unit = "minute" if minutes == 1 else "minutes"
        return f"{minutes} {unit}"
    unit = "seconde" if seconds == 1 else "secondes"
    return f"{seconds} {unit}"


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


class ServiceOccupeError(BusinessLogicError):
    """Le serveur fait déjà trop de travaux lourds : il faut réessayer bientôt."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "service_occupe"
    default_message = "Le serveur est occupé. Réessayez dans quelques secondes."


class AuthentificationError(BusinessLogicError):
    """Identifiants invalides ou compte désactivé (UC-01)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = "authentification_echouee"
    default_message = "Authentification impossible."


class TropDeTentativesError(BusinessLogicError):
    """Compte temporairement verrouillé après plusieurs échecs de connexion."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_code = "trop_de_tentatives"
    default_message = "Trop de tentatives de connexion échouées."

    def __init__(
        self,
        retry_after: int,
        message: str | None = None,
        *,
        code: str | None = None,
    ) -> None:
        self.retry_after = max(1, int(retry_after))
        default = (
            "Trop de tentatives de connexion échouées. "
            f"Réessayez dans {format_delay(self.retry_after)}."
        )
        super().__init__(message or default, code=code)


def _log(exc: Exception, context: dict[str, Any], status_code: int, data: Any) -> None:
    request = context.get("request")
    if request is not None:
        log_failed_operation(
            exc,
            request=request,
            status_code=status_code,
            response_data=data,
        )


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """Gestionnaire DRF global : normalise et journalise toutes les erreurs."""

    if isinstance(exc, BusinessLogicError):
        data = {"detail": exc.message, "code": exc.code}
        _log(exc, context, exc.status_code, data)
        response = Response(data, status=exc.status_code)
        if getattr(exc, "retry_after", None):
            response["Retry-After"] = str(exc.retry_after)
        return response

    response = exception_handler(exc, context)
    if response is None:
        # Exception non prévue : Django renverra une 500, on garde une trace.
        _log(exc, context, status.HTTP_500_INTERNAL_SERVER_ERROR, None)
        return None

    # Throttling DRF : message homogène en français. On ne journalise pas
    # ces rejets dans les fichiers d'erreur pour éviter un remplissage disque
    # lors d'une attaque par force brute.
    if isinstance(exc, Throttled):
        wait = int(getattr(exc, "wait", 0) or 0)
        response.data = {
            "detail": (
                "Trop de tentatives. "
                f"Réessayez dans {format_delay(max(1, wait))}."
            ),
            "code": "trop_de_requetes",
        }
        return response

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

    _log(exc, context, response.status_code, response.data)
    return response
