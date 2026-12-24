"""Réglages de tests d'intégration sur SQL Server et Redis réels.

Utilisés par le job CI « Intégration SQL Server + Redis » et disponibles sur
un poste connecté à une cible de test. Les paramètres de connexion viennent
des variables d'environnement MSSQL_* et REDIS_URL.
"""

import os

from .test import *  # noqa: F401, F403


def _required(name: str, default: str = "") -> str:
    value = (os.getenv(name) or default).strip()
    if not value:
        raise RuntimeError(
            f"Variable d'environnement obligatoire pour les tests d'intégration : {name}"
        )
    return value


DATABASES = {
    "default": {
        "ENGINE": "config.db.mssql",
        "NAME": _required("MSSQL_DB", "gestion_parc_it_test"),
        "USER": _required("MSSQL_USER", "sa"),
        "PASSWORD": _required("MSSQL_PASSWORD"),
        "HOST": _required("MSSQL_HOST", "127.0.0.1"),
        "PORT": int(os.getenv("MSSQL_PORT") or "1433"),
        "OPTIONS": {
            "driver": os.getenv("MSSQL_DRIVER") or "ODBC Driver 18 for SQL Server",
            "extra_params": os.getenv("MSSQL_EXTRA_PARAMS")
            or "Encrypt=yes;TrustServerCertificate=yes;",
        },
        "TEST": {"NAME": os.getenv("MSSQL_TEST_DB") or "test_gestion_parc_it"},
    }
}

REDIS_URL = os.getenv("REDIS_URL") or "redis://127.0.0.1:6379"

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{REDIS_URL}/1",
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "IGNORE_EXCEPTIONS": True,
        },
        "KEY_PREFIX": "parc_it_test",
        "TIMEOUT": 300,
    }
}
