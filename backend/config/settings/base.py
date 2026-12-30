import os
from datetime import timedelta
from pathlib import Path

from celery.schedules import crontab
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

# Pas de clé de repli en dur : la production exige DJANGO_SECRET_KEY (>= 50
# caractères) et les réglages dev/test fournissent leur propre clé locale.
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")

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
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "apps.core.middleware.AdminAccessMiddleware",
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

# Journalisation : dossier commun aux logs applicatifs et aux échecs détaillés.
LOG_DIR = Path(os.getenv("LOG_DIR") or (BASE_DIR / "logs"))
# Journalisation des opérations échouées (un fichier texte par échec).
ERROR_LOG_DIR = LOG_DIR
ERROR_LOG_MAX_BYTES = int(os.getenv("ERROR_LOG_MAX_BYTES") or str(5 * 1024 * 1024))
ERROR_LOG_RETENTION_DAYS = int(os.getenv("ERROR_LOG_RETENTION_DAYS") or "30")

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
    "DEFAULT_THROTTLE_RATES": {
        "login": os.getenv("LOGIN_THROTTLE_RATE", "10/min"),
        "token_refresh": os.getenv("TOKEN_REFRESH_THROTTLE_RATE", "60/min"),
        "change_password": os.getenv("CHANGE_PASSWORD_THROTTLE_RATE", "5/min"),
        "reset_password": os.getenv("RESET_PASSWORD_THROTTLE_RATE", "20/min"),
        "toggle_active": os.getenv("TOGGLE_ACTIVE_THROTTLE_RATE", "30/min"),
        # Tests et lectures SNMP, par utilisateur.
        "snmp": os.getenv("SNMP_THROTTLE_RATE", "20/min"),
    },
}

# Cookies de session : HttpOnly et SameSite explicites. Le cookie csrftoken
# reste volontairement lisible par le front React (double-submit cookie).
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False

# Verrouillage temporaire par compte après plusieurs échecs de connexion.
LOGIN_MAX_FAILED_ATTEMPTS = int(os.getenv("LOGIN_MAX_FAILED_ATTEMPTS", "5"))
LOGIN_FAILURE_WINDOW_SECONDS = int(os.getenv("LOGIN_FAILURE_WINDOW_SECONDS", "900"))
LOGIN_LOCKOUT_SECONDS = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "900"))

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
    # Noms d'enums stables et explicites (évite les collisions `categorie`/`statut`).
    "ENUM_NAME_OVERRIDES": {
        "CategorieInvestissementEnum": "apps.catalog.models.CATEGORIE_INVESTISSEMENT_CHOICES",
        "CategorieConsommableEnum": "apps.catalog.models.CATEGORIE_CONSOMMABLE_CHOICES",
        "StatutInvestissementEnum": "apps.catalog.models.STATUT_INVESTISSEMENT_CHOICES",
        "StatutConsommableEnum": "apps.catalog.models.STATUT_CONSOMMABLE_CHOICES",
    },
}

# Documentation OpenAPI : active en développement/test, désactivée en prod par défaut.
API_DOCS_ENABLED = os.getenv("API_DOCS_ENABLED", "True").lower() == "true"

# Restriction de /admin/ : None = aucune restriction (dev/test).
# La production le surcharge avec une liste de réseaux IP/CIDR.
ADMIN_ALLOWED_NETWORKS = None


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
# Nombre d'équipements interrogés en même temps par la lecture planifiée.
SNMP_LECTURES_SIMULTANEES = int(os.getenv("SNMP_LECTURES_SIMULTANEES", "10"))

# Bons PDF créés en même temps, et attente maximale avant de répondre « occupé ».
PDF_MAX_SIMULTANES = int(os.getenv("PDF_MAX_SIMULTANES", "2"))
PDF_ATTENTE_SECONDES = float(os.getenv("PDF_ATTENTE_SECONDES", "5"))
