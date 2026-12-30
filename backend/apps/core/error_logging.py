"""Journalisation détaillée des opérations échouées pour les développeurs.

Chaque échec HTTP produit (ou complète) un fichier texte dans ``BASE_DIR/logs``
nommé ``<OPERATION>_<CODE_HTTP>_<JJ-MM-AAAA>.txt``. Le contenu est destiné au
diagnostic backend : requête, utilisateur, corps assaini, exception et trace.
Les données sensibles (mots de passe, jetons, communautés SNMP) sont masquées.
"""

from __future__ import annotations

import json
import re
import time
import traceback
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils import timezone

# Opérations lisibles déduites du nom d'URL et de la méthode HTTP.
OPERATION_NAMES: dict[tuple[str, str], str] = {
    # Authentification et organisation
    ("GET", "auth-me"): "CHARGE_PROFIL",
    ("GET", "departement-list-create"): "LISTE_DEPARTEMENTS",
    ("GET", "departement-detail"): "CONSULTE_DEPARTEMENT",
    ("GET", "employe-list-create"): "LISTE_EMPLOYES",
    ("GET", "employe-detail"): "CONSULTE_EMPLOYE",
    ("POST", "auth-login"): "CONNEXION",
    ("POST", "auth-refresh"): "RAFRAICHIT_SESSION",
    ("POST", "auth-logout"): "DECONNEXION",
    ("POST", "auth-change-password"): "MODIFIE_MOT_DE_PASSE",
    ("POST", "departement-list-create"): "AJOUTE_DEPARTEMENT",
    ("PUT", "departement-detail"): "MODIFIE_DEPARTEMENT",
    ("PATCH", "departement-detail"): "MODIFIE_DEPARTEMENT",
    ("DELETE", "departement-detail"): "SUPPRIME_DEPARTEMENT",
    ("POST", "employe-list-create"): "AJOUTE_EMPLOYE",
    ("PUT", "employe-detail"): "MODIFIE_EMPLOYE",
    ("PATCH", "employe-detail"): "MODIFIE_EMPLOYE",
    ("POST", "employe-toggle-active"): "CHANGE_ETAT_EMPLOYE",
    ("POST", "employe-reset-password"): "REINITIALISE_MOT_DE_PASSE",
    # Catalogue
    ("GET", "type-inv-list-create"): "LISTE_TYPES_INVESTISSEMENT",
    ("GET", "type-inv-detail"): "CONSULTE_TYPE_INVESTISSEMENT",
    ("GET", "type-inv-compatibilites"): "CONSULTE_COMPATIBILITES",
    ("GET", "investissement-list-create"): "LISTE_INVESTISSEMENTS",
    ("GET", "investissement-next-code"): "GENERE_CODE_INVESTISSEMENT",
    ("GET", "investissement-detail"): "CONSULTE_INVESTISSEMENT",
    ("GET", "type-cons-list-create"): "LISTE_TYPES_CONSOMABLE",
    ("GET", "type-cons-detail"): "CONSULTE_TYPE_CONSOMABLE",
    ("GET", "consommable-list-create"): "LISTE_CONSOMMABLES",
    ("GET", "consommable-detail"): "CONSULTE_CONSOMMABLE",
    ("POST", "type-inv-list-create"): "AJOUTE_TYPE_INVESTISSEMENT",
    ("PUT", "type-inv-detail"): "MODIFIE_TYPE_INVESTISSEMENT",
    ("PATCH", "type-inv-detail"): "MODIFIE_TYPE_INVESTISSEMENT",
    ("DELETE", "type-inv-detail"): "SUPPRIME_TYPE_INVESTISSEMENT",
    ("PUT", "type-inv-compatibilites"): "MODIFIE_COMPATIBILITES",
    ("PATCH", "type-inv-compatibilites"): "MODIFIE_COMPATIBILITES",
    ("POST", "investissement-list-create"): "AJOUTE_INVESTISSEMENT",
    ("PUT", "investissement-detail"): "MODIFIE_INVESTISSEMENT",
    ("PATCH", "investissement-detail"): "MODIFIE_INVESTISSEMENT",
    ("POST", "investissement-statut"): "CHANGE_STATUT_INVESTISSEMENT",
    ("POST", "type-cons-list-create"): "AJOUTE_TYPE_CONSOMABLE",
    ("PUT", "type-cons-detail"): "MODIFIE_TYPE_CONSOMABLE",
    ("PATCH", "type-cons-detail"): "MODIFIE_TYPE_CONSOMABLE",
    ("DELETE", "type-cons-detail"): "SUPPRIME_TYPE_CONSOMABLE",
    ("POST", "consommable-list-create"): "AJOUTE_CONSOMMABLE",
    ("PUT", "consommable-detail"): "MODIFIE_CONSOMMABLE",
    ("PATCH", "consommable-detail"): "MODIFIE_CONSOMMABLE",
    ("POST", "consommable-statut"): "CHANGE_STATUT_CONSOMMABLE",
    # Mouvements de stock
    ("GET", "approvisionnement-list-create"): "LISTE_APPROVISIONNEMENTS",
    ("GET", "approvisionnement-detail"): "CONSULTE_APPROVISIONNEMENT",
    ("GET", "affectation-list-create"): "LISTE_AFFECTATIONS",
    ("GET", "affectation-detail"): "CONSULTE_AFFECTATION",
    ("GET", "dotation-list-create"): "LISTE_DOTATIONS",
    ("GET", "dotation-detail"): "CONSULTE_DOTATION",
    ("POST", "approvisionnement-list-create"): "AJOUTE_APPROVISIONNEMENT",
    ("POST", "affectation-list-create"): "AJOUTE_AFFECTATION",
    ("GET", "affectation-bon-pdf"): "GENERE_BON_AFFECTATION",
    ("POST", "affectation-bon-pdf"): "GENERE_BON_AFFECTATION",
    ("POST", "dotation-list-create"): "AJOUTE_DOTATION",
    ("GET", "dotation-bon-pdf"): "GENERE_BON_DOTATION",
    ("POST", "dotation-bon-pdf"): "GENERE_BON_DOTATION",
    # Suivi d'exploitation
    ("GET", "installation-list-create"): "LISTE_INSTALLATIONS",
    ("GET", "installation-detail"): "CONSULTE_INSTALLATION",
    ("GET", "releve-compteur-list-create"): "LISTE_RELEVES_COMPTEUR",
    ("GET", "releve-compteur-detail"): "CONSULTE_RELEVE_COMPTEUR",
    ("GET", "releve-compteur-derniere-lecture"): "DERNIERE_LECTURE_SNMP",
    ("GET", "retour-list-create"): "LISTE_RETOURS",
    ("GET", "retour-detail"): "CONSULTE_RETOUR",
    ("POST", "installation-list-create"): "AJOUTE_INSTALLATION",
    ("POST", "installation-equipement"): "INSTALLE_EQUIPEMENT",
    ("POST", "installation-equipement-tester-snmp"): "TESTE_CONNEXION_SNMP",
    ("POST", "installation-retirer"): "RETIRE_CONSOMMABLE",
    ("POST", "releve-compteur-list-create"): "AJOUTE_RELEVE_COMPTEUR",
    ("POST", "releve-compteur-lire-snmp"): "LIT_COMPTEUR_SNMP",
    ("POST", "retour-list-create"): "AJOUTE_RETOUR",
    ("POST", "retour-diagnostiquer"): "DIAGNOSTIQUE_RETOUR",
}

# Un champ dont le nom contient l'un de ces mots est toujours masqué
# (`nouveau_mot_de_passe`, `password2`...).
SENSITIVE_KEY_PARTS = ("mot_de_passe", "password")

SENSITIVE_KEYS = {
    "access",
    "access_token",
    "authorization",
    "community",
    "confirmation",
    "csrfmiddlewaretoken",
    "refresh",
    "refresh_token",
    "secret",
    "snmp_community",
    "token",
}

MAX_BODY_LENGTH = 4000


def _is_sensitive(key: str) -> bool:
    name = key.lower()
    return name in SENSITIVE_KEYS or any(part in name for part in SENSITIVE_KEY_PARTS)


def _sanitize(value: Any, key: str = "") -> Any:
    """Masque récursivement les valeurs sensibles avant écriture sur disque."""
    if _is_sensitive(key):
        return "***"
    if isinstance(value, dict):
        return {item_key: _sanitize(item_value, str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    return value


def _serialize(data: Any) -> str:
    if data is None:
        return "(vide)"
    try:
        sanitized = _sanitize(data)
        text = json.dumps(sanitized, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        text = str(data)
    if len(text) > MAX_BODY_LENGTH:
        return f"{text[:MAX_BODY_LENGTH]}… (tronqué)"
    return text


def _request_body(request: Any) -> Any:
    raw = None
    try:
        raw = request.body
    except Exception:  # pragma: no cover - flux déjà consommé
        raw = None

    if raw:
        text = raw.decode("utf-8", errors="replace")
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            # Un texte brut ne peut pas être masqué champ par champ : il pourrait
            # contenir un mot de passe, on ne l'écrit donc jamais.
            return f"(corps non JSON de {len(raw)} octets, non journalisé)"

    try:
        return getattr(request, "data", None)
    except Exception:  # pragma: no cover - corps illisible
        return "(corps illisible)"


def _operation_name(request: Any, method: str) -> str:
    url_name = ""
    resolver_match = getattr(request, "resolver_match", None)
    if resolver_match is not None:
        url_name = resolver_match.url_name or ""

    known = OPERATION_NAMES.get((method, url_name))
    if known:
        return known

    if url_name:
        fallback = f"{method}_{url_name}"
    else:
        fallback = f"{method}_{getattr(request, 'path', 'OPERATION')}"
    normalized = re.sub(r"[^A-Za-z0-9]+", "_", fallback).strip("_").upper()
    return normalized or "OPERATION_INCONNUE"


def _error_code(response_data: Any, exc: Exception) -> str:
    if isinstance(response_data, dict):
        code = response_data.get("code")
        if isinstance(code, str) and code.strip():
            return code.strip()
    return getattr(exc, "default_code", None) or exc.__class__.__name__


def _log_directory() -> Path:
    directory = Path(getattr(settings, "ERROR_LOG_DIR", Path(settings.BASE_DIR) / "logs"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


# Mémorise la dernière purge par dossier pour ne pas parcourir le disque à
# chaque erreur (protection contre le remplissage lors d'une attaque).
_PRUNED_DIRS: dict[Path, str] = {}


def _rotate_if_needed(path: Path) -> None:
    """Archive le fichier courant en ``.1`` avant qu'il ne dépasse la limite."""
    max_bytes = int(getattr(settings, "ERROR_LOG_MAX_BYTES", 5 * 1024 * 1024))
    if max_bytes <= 0 or not path.exists():
        return
    try:
        if path.stat().st_size < max_bytes:
            return
        backup = path.with_name(f"{path.name}.1")
        backup.unlink(missing_ok=True)
        path.replace(backup)
    except OSError:
        return


def _prune_old_files(directory: Path) -> None:
    """Supprime les journaux d'erreur plus anciens que la rétention configurée."""
    retention_days = int(getattr(settings, "ERROR_LOG_RETENTION_DAYS", 30))
    if retention_days <= 0:
        return

    today = timezone.localtime().strftime("%Y-%m-%d")
    if _PRUNED_DIRS.get(directory) == today:
        return
    _PRUNED_DIRS[directory] = today

    cutoff = time.time() - retention_days * 86400
    try:
        candidates = list(directory.iterdir())
    except OSError:
        return

    for candidate in candidates:
        if not candidate.is_file() or ".txt" not in candidate.name:
            continue
        try:
            if candidate.stat().st_mtime < cutoff:
                candidate.unlink(missing_ok=True)
        except OSError:
            continue


def log_failed_operation(
    exc: Exception,
    *,
    request: Any,
    status_code: int,
    response_data: Any = None,
) -> Path | None:
    """Écrit (ou complète) le journal texte d'une opération échouée."""
    try:
        method = getattr(request, "method", "UNKNOWN").upper()
        operation = _operation_name(request, method)
        now = timezone.localtime()
        filename = f"{operation}_{status_code}_{now.strftime('%d-%m-%Y')}.txt"
        path = _log_directory() / filename
        _prune_old_files(path.parent)
        _rotate_if_needed(path)

        user = getattr(request, "user", None)
        user_label = "anonyme"
        if user is not None and getattr(user, "is_authenticated", False):
            user_label = f"{getattr(user, 'pk', '?')} · {getattr(user, 'email', '(sans email)')}"

        headers = {
            key: value
            for key, value in getattr(request, "headers", {}).items()
            if key.lower() in {"content-type", "referer", "user-agent", "x-forwarded-for"}
        }

        lines = [
            "=" * 78,
            f"Date          : {now.isoformat()}",
            f"Opération     : {operation}",
            f"Statut HTTP   : {status_code}",
            f"Code interne  : {_error_code(response_data, exc)}",
            f"Méthode       : {method}",
            f"URL           : {getattr(request, 'path', '?')}",
            f"Utilisateur   : {user_label}",
            f"Exception     : {exc.__class__.__module__}.{exc.__class__.__name__}",
            f"Message       : {exc}",
            "",
            "--- En-têtes ---",
            _serialize(headers),
            "",
            "--- Query params ---",
            _serialize(getattr(request, "query_params", None) or getattr(request, "GET", None)),
            "",
            "--- Corps de requête (assaini) ---",
            _serialize(_request_body(request)),
            "",
            "--- Réponse (assainie) ---",
            _serialize(response_data),
            "",
            "--- Trace ---",
            "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).strip()
            or "(pas de trace disponible)",
            "",
        ]

        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))

        return path
    except Exception:  # pragma: no cover - la journalisation ne doit jamais bloquer
        return None
