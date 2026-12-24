"""Initialisation optionnelle de Sentry pour la production.

Sentry reste totalement inactif si ``SENTRY_DSN`` n'est pas défini : le
développement et les tests n'envoient donc aucune donnée. Les données
personnelles et les corps de requêtes sont désactivés pour éviter de
transmettre mots de passe, jetons ou communautés SNMP.
"""

from __future__ import annotations

import logging
import os

from django.core.exceptions import ImproperlyConfigured


def _float_env(name: str, default: float) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(
            f"La variable d'environnement {name} doit être un nombre décimal."
        ) from exc
    if value < 0 or value > 1:
        raise ImproperlyConfigured(
            f"La variable d'environnement {name} doit être comprise entre 0 et 1."
        )
    return value


def init_sentry() -> bool:
    """Initialise Sentry si ``SENTRY_DSN`` est défini ; retourne True si actif."""
    dsn = (os.getenv("SENTRY_DSN") or "").strip()
    if not dsn:
        return False

    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    environment = (os.getenv("SENTRY_ENVIRONMENT") or "production").strip()
    release = (os.getenv("SENTRY_RELEASE") or "").strip() or None

    sentry_sdk.init(
        dsn=dsn,
        environment=environment or "production",
        release=release,
        traces_sample_rate=_float_env("SENTRY_TRACES_SAMPLE_RATE", 0.0),
        max_request_body_size="never",
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_bodies": [],
            "url_query_params": {"mode": "denylist"},
            "stack_frame_variables": False,
            "database_query_data": False,
        },
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
    )
    return True
