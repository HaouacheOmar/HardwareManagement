import os

from .base import *  # noqa: F401, F403

# Clé locale de développement uniquement (jamais utilisée en production).
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or "dev-only-secret-key-not-for-production"

DEBUG = True

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "0.0.0.0", "*"]


CORS_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

# Cookies autorisés en HTTP local (sans HTTPS)
AUTH_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SESSION_COOKIE_SECURE = False


INSTALLED_APPS += ["debug_toolbar"]  # noqa: F405
MIDDLEWARE.insert(0, "debug_toolbar.middleware.DebugToolbarMiddleware")  # noqa: F405

INTERNAL_IPS = ["127.0.0.1", "localhost"]

# Affiche les requêtes SQL exécutées dans la console en développement
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "loggers": {
        "django.db.backends": {
            "handlers": ["console"],
            "level": os.getenv("SQL_LOG_LEVEL", "INFO"),  # Passer à DEBUG dans .env pour voir chaque requête SQL
        },
    },
}

# Cache en mémoire pour le développement local : Redis n'est pas requis.
# Sans cela, chaque accès au cache attend le timeout Redis (~4 s) avant
# d'échouer silencieusement (IGNORE_EXCEPTIONS), ce qui ralentit fortement
# la connexion, les listes mises en cache, etc.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "parc-it-dev",
    }
}

DATABASES = {
    "default": {
        "ENGINE": "config.db.mssql",
        "NAME": os.getenv("DEV_MSSQL_DB") or "HardwareMonitoring_DEV",
        "USER": os.getenv("MSSQL_USER", ""),
        "PASSWORD": os.getenv("MSSQL_PASSWORD", ""),
        "HOST": os.getenv("MSSQL_HOST", ""),
        "PORT": int(os.getenv("MSSQL_PORT") or "1433"),
        "CONN_MAX_AGE": 600,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "driver": os.getenv("MSSQL_DRIVER") or "ODBC Driver 18 for SQL Server",
            "extra_params": "Encrypt=yes;TrustServerCertificate=yes;",
        },
    }
}
