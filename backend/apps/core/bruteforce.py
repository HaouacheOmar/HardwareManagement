"""Protection contre les tentatives de connexion répétées (force brute).

Deux niveaux complémentaires :

- le throttling par adresse IP est assuré par DRF (`ScopedRateThrottle`) sur
  les vues d'authentification ;
- le verrouillage temporaire par compte est géré ici, via le cache (Redis en
  production). Les clés sont hachées pour ne pas exposer les emails en clair.

En cas d'indisponibilité du cache, la protection échoue en mode « ouvert »
(fail-open) : la connexion reste possible et l'incident est journalisé.
"""

from __future__ import annotations

import hashlib
import logging
import math
import time

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

KEY_PREFIX = "auth:login"

DEFAULT_MAX_FAILED_ATTEMPTS = 5
DEFAULT_FAILURE_WINDOW_SECONDS = 900
DEFAULT_LOCKOUT_SECONDS = 900


def _email_digest(email: str) -> str:
    normalized = (email or "").strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _failures_key(email: str) -> str:
    return f"{KEY_PREFIX}:failures:{_email_digest(email)}"


def _lock_key(email: str) -> str:
    return f"{KEY_PREFIX}:lock:{_email_digest(email)}"


def _now() -> float:
    """Horloge isolée pour faciliter les tests d'expiration."""
    return time.time()


def remaining_lockout_seconds(email: str) -> int:
    """Retourne le nombre de secondes de verrouillage restantes (0 si libre)."""
    try:
        lock_until = cache.get(_lock_key(email))
    except Exception as exc:  # pragma: no cover - dépend du backend de cache
        logger.warning("Lecture du verrouillage impossible : %s", exc)
        return 0

    if not isinstance(lock_until, (int, float)):
        return 0

    remaining = int(math.ceil(lock_until - _now()))
    if remaining <= 0:
        try:
            cache.delete(_lock_key(email))
        except Exception as exc:  # pragma: no cover
            logger.warning("Purge du verrouillage impossible : %s", exc)
        return 0
    return remaining


def register_failed_attempt(email: str) -> int:
    """Enregistre un échec de connexion et verrouille le compte si besoin.

    Retourne la durée de verrouillage en secondes (0 si le compte n'est pas
    encore verrouillé).
    """
    max_attempts = int(
        getattr(settings, "LOGIN_MAX_FAILED_ATTEMPTS", DEFAULT_MAX_FAILED_ATTEMPTS)
    )
    window = int(
        getattr(
            settings,
            "LOGIN_FAILURE_WINDOW_SECONDS",
            DEFAULT_FAILURE_WINDOW_SECONDS,
        )
    )
    lockout = int(getattr(settings, "LOGIN_LOCKOUT_SECONDS", DEFAULT_LOCKOUT_SECONDS))

    key = _failures_key(email)
    try:
        count = 1 if cache.add(key, 1, timeout=window) else cache.incr(key)
    except ValueError:
        # Clé expirée entre `add` et `incr` : on repart de 1.
        try:
            cache.set(key, 1, timeout=window)
            count = 1
        except Exception as exc:  # pragma: no cover - cache indisponible
            logger.warning("Enregistrement des échecs de connexion impossible : %s", exc)
            return 0
    except Exception as exc:  # pragma: no cover - cache indisponible
        logger.warning("Enregistrement des échecs de connexion impossible : %s", exc)
        return 0

    if not isinstance(count, int):
        # Backend configuré avec IGNORE_EXCEPTIONS : panne silencieuse.
        return 0

    if count >= max_attempts:
        try:
            cache.set(_lock_key(email), _now() + lockout, timeout=lockout)
            cache.delete(key)
        except Exception as exc:  # pragma: no cover - cache indisponible
            logger.warning("Pose du verrouillage impossible : %s", exc)
            return 0
        return lockout

    return 0


def reset_failed_attempts(email: str) -> None:
    """Efface le compteur d'échecs après une connexion réussie."""
    try:
        cache.delete(_failures_key(email))
        cache.delete(_lock_key(email))
    except Exception as exc:  # pragma: no cover - cache indisponible
        logger.warning("Réinitialisation des échecs de connexion impossible : %s", exc)
