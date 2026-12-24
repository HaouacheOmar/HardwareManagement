import ipaddress
import os

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

from config.sentry import init_sentry

from .base import *  # noqa: F401, F403


def _env(name: str) -> str:
    """Retourne une variable d'environnement obligatoire ou échoue au démarrage."""
    value = os.getenv(name, "").strip()
    if not value:
        raise ImproperlyConfigured(
            f"La variable d'environnement {name} doit être définie en production."
        )
    return value


def _env_list(name: str) -> list[str]:
    """Lit une liste séparée par des virgules et refuse une liste vide."""
    values = [item.strip() for item in _env(name).split(",") if item.strip()]
    if not values:
        raise ImproperlyConfigured(
            f"La variable d'environnement {name} doit contenir au moins une valeur."
        )
    return values


def _env_networks(name: str) -> list:
    """Lit une liste de réseaux IP/CIDR ; vide = aucun accès autorisé."""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return []
    networks = []
    for item in raw.split(","):
        value = item.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError as exc:
            raise ImproperlyConfigured(
                f"La variable d'environnement {name} contient un réseau invalide : {value}"
            ) from exc
    return networks


DEBUG = False

if not SECRET_KEY or len(SECRET_KEY) < 50:  # noqa: F405
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY doit être défini en production (au moins 50 caractères)."
    )

ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS")

CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = _env_list("CSRF_TRUSTED_ORIGINS")

# Documentation OpenAPI désactivée par défaut en production ; ne l'activer
# que si l'accès est restreint par un autre moyen (réseau, VPN, etc.).
API_DOCS_ENABLED = os.getenv("API_DOCS_ENABLED", "False").lower() == "true"

# /admin/ n'est accessible que depuis les réseaux listés (CIDR). Une valeur
# vide ferme complètement l'administration (sans faire échouer le démarrage).
ADMIN_ALLOWED_NETWORKS = _env_networks("ADMIN_ALLOWED_NETWORKS")

# Derrière IIS + ARR, X-Forwarded-For contient l'IP client suivie des proxies.
# NUM_PROXIES=1 indique à DRF de retenir la dernière IP (celle ajoutée par ARR)
# pour le throttling par client.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405
    "NUM_PROXIES": int(os.getenv("NUM_PROXIES") or "1"),
}

REDIS_URL = _env("REDIS_URL")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "True").lower() == "true"

AUTH_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Content-Security-Policy émise par Django (alignée sur deploy/windows/web.config).
# 'unsafe-inline' et cdn.jsdelivr.net sont requis par Swagger UI et l'admin Django.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.UNSAFE_INLINE, "https://cdn.jsdelivr.net"],
    # Google Fonts est chargé par index.html du frontend React.
    "style-src": [
        CSP.SELF,
        CSP.UNSAFE_INLINE,
        "https://cdn.jsdelivr.net",
        "https://fonts.googleapis.com",
    ],
    "img-src": [CSP.SELF, "data:"],
    "font-src": [CSP.SELF, "data:", "https://fonts.gstatic.com"],
    "connect-src": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "object-src": [CSP.NONE],
}

DATABASES = {
    "default": {
        "ENGINE": "config.db.mssql",
        "NAME": _env("MSSQL_DB"),
        "USER": _env("MSSQL_USER"),
        "PASSWORD": _env("MSSQL_PASSWORD"),
        "HOST": _env("MSSQL_HOST"),
        "PORT": int(os.getenv("MSSQL_PORT") or "1433"),
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE") or "600"),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "driver": os.getenv("MSSQL_DRIVER") or "ODBC Driver 18 for SQL Server",
            "extra_params": os.getenv("MSSQL_EXTRA_PARAMS")
            or "Encrypt=yes;TrustServerCertificate=no;",
        },
    }
}

# La communauté SNMP par défaut ("public") ne doit pas être utilisée implicitement.
SNMP_DEFAULT_COMMUNITY = _env("SNMP_DEFAULT_COMMUNITY")

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}


# Chaque service Windows (Waitress, Celery worker, Celery beat) doit définir
# son propre LOG_FILE_NAME pour éviter que plusieurs processus n'écrivent dans
# le même fichier au moment de la rotation (verrouillage Windows).
LOG_DIR.mkdir(parents=True, exist_ok=True)  # noqa: F405
LOG_FILE_NAME = os.getenv("LOG_FILE_NAME") or "app.log"
LOG_LEVEL = (os.getenv("LOG_LEVEL") or "INFO").upper()
DJANGO_LOG_LEVEL = (os.getenv("DJANGO_LOG_LEVEL") or "WARNING").upper()
LOG_MAX_BYTES = int(os.getenv("LOG_MAX_BYTES") or str(10 * 1024 * 1024))
LOG_BACKUP_COUNT = int(os.getenv("LOG_BACKUP_COUNT") or "10")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {process:d} {threadName} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_DIR / LOG_FILE_NAME),  # noqa: F405
            "maxBytes": LOG_MAX_BYTES,
            "backupCount": LOG_BACKUP_COUNT,
            "encoding": "utf-8",
            "delay": True,
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console", "file"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {
            "level": DJANGO_LOG_LEVEL,
            "propagate": True,
        },
        "apps": {
            "level": LOG_LEVEL,
            "propagate": True,
        },
        "celery": {
            "level": LOG_LEVEL,
            "propagate": True,
        },
        "waitress": {
            "level": LOG_LEVEL,
            "propagate": True,
        },
    },
}

init_sentry()
