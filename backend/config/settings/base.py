import os
from datetime import timedelta
from pathlib import Path

from celery.schedules import crontab
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-dev-key-change-in-production")

DEBUG = False

ALLOWED_HOSTS = []


DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
]

LOCAL_APPS = [
    "apps.core",
    "apps.organization",
    "apps.catalog",
    "apps.inventory",
    "apps.tracking",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS


MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"


AUTH_USER_MODEL = "organization.Employe"

# DATABASES = {
#     "default": {
#         "ENGINE": "mssql",
#         "NAME": os.getenv("MSSQL_DB", "gestion_parc_it"),
#         "USER": os.getenv("MSSQL_USER", "sa"),
#         "PASSWORD": os.getenv("MSSQL_PASSWORD", ""),
#         "HOST": os.getenv("MSSQL_HOST", "localhost"),
#         "PORT": os.getenv("MSSQL_PORT", "1433"),
#         "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "0")),
#         "OPTIONS": {
#             "driver": os.getenv("MSSQL_DRIVER", "ODBC Driver 18 for SQL Server"),
#             "extra_params": os.getenv(
#                 "MSSQL_EXTRA_PARAMS",
#                 "TrustServerCertificate=yes;Encrypt=yes;",
#             ),
#         },
#     }
# }

USE_TZ = True
LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]




DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Journalisation des opérations échouées (un fichier texte par échec).
ERROR_LOG_DIR = BASE_DIR / "logs"

REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardResultsSetPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "apps.core.exceptions.custom_exception_handler",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.core.authentication.CookieJWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "CHECK_REVOKE_TOKEN": True,
}

# Cookies HttpOnly porteurs des JWT (voir apps/core/cookies.py).
JWT_AUTH_COOKIE = "parc_access_token"
JWT_REFRESH_COOKIE = "parc_refresh_token"
# Doit rester un préfixe des routes `auth/` montées dans config/urls.py.
JWT_REFRESH_COOKIE_PATH = "/api/v1/auth/"

SPECTACULAR_SETTINGS = {
    "TITLE": "API Gestion du Parc Informatique & Consommables",
    "DESCRIPTION": "Documentation REST complète.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}


REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{REDIS_URL}/1",
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "IGNORE_EXCEPTIONS": True,
        },
        "KEY_PREFIX": "parc_it",
        "TIMEOUT": 300,
    }
}

CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", f"{REDIS_URL}/0")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", f"{REDIS_URL}/2")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE

# Relevé SNMP planifié des imprimantes supervisées : tous les jours à 02:00.
CELERY_BEAT_SCHEDULE = {
    "tracking.lire_compteurs_snmp": {
        "task": "tracking.lire_compteurs_snmp",
        "schedule": crontab(hour=2, minute=0),
    },
}

# Supervision SNMP des imprimantes (relevés de compteurs).
SNMP_DEFAULT_COMMUNITY = os.getenv("SNMP_DEFAULT_COMMUNITY", "public")
SNMP_TIMEOUT = float(os.getenv("SNMP_TIMEOUT", "2"))
SNMP_RETRIES = int(os.getenv("SNMP_RETRIES", "1"))
