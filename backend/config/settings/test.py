"""Réglages dédiés aux tests automatisés (rapides, sans infrastructure).

Les tests s'exécutent sur SQLite en mémoire : aucune instance SQL Server, Redis
ou Celery n'est nécessaire sur un poste de développement ou en intégration
continue.
"""

import tempfile
from pathlib import Path

from .base import *  # noqa: F401, F403

# Clé dédiée aux tests automatisés (jamais utilisée en production).
SECRET_KEY = "test-only-secret-key-not-for-production"

DEBUG = False

# Les tests ne doivent pas polluer les journaux de développement.
ERROR_LOG_DIR = Path(tempfile.gettempdir()) / "parc_it_test_logs"

ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# WhiteNoise sert des fichiers statiques collectés : inutile en test.
MIDDLEWARE = [
    middleware
    for middleware in MIDDLEWARE  # noqa: F405
    if middleware != "whitenoise.middleware.WhiteNoiseMiddleware"
]

# Les tâches asynchrones sont exécutées en synchrone pendant les tests.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
