import os

from .base import *  # noqa: F401, F403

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

# DATABASES = {
#     "default": {
#         "ENGINE": "mssql",
#         "NAME": os.getenv("MSSQL_DB", "gestion_parc_it"),
#         "USER": os.getenv("MSSQL_USER", "sa"),
#         "PASSWORD": os.getenv("MSSQL_PASSWORD", "StrongPassword!2026"),
#         "HOST": os.getenv("MSSQL_HOST", "localhost"),
#         "PORT": os.getenv("MSSQL_PORT", "1433"),
#         "OPTIONS": {
#             "driver": os.getenv("MSSQL_DRIVER", "ODBC Driver 18 for SQL Server"),
#             "extra_params": os.getenv(
#                 "MSSQL_EXTRA_PARAMS",
#                 "TrustServerCertificate=yes;Encrypt=yes;",
#             ),
#         },
#     }
# }
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',  # noqa: F405
    }
}
