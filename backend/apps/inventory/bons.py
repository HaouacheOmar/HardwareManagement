"""Création des bons d'affectation et de dotation à télécharger (PDF).

Un navigateur Edge ou Chrome, lancé sans fenêtre, imprime la page HTML du bon.
Tout se passe dans un dossier temporaire propre à chaque demande : rien ne
reste sur le disque et deux demandes ne peuvent pas se gêner.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string

from apps.core.exceptions import ServiceOccupeError

from .selectors import bons_affectation, bons_dotation

logger = logging.getLogger(__name__)

# Un navigateur consomme beaucoup de mémoire : on limite combien tournent en
# même temps. La limite vaut pour un processus serveur (Waitress en a un seul).
_places = threading.BoundedSemaphore(settings.PDF_MAX_SIMULTANES)


@dataclass(frozen=True)
class Bon:
    """Bon prêt à télécharger ; ``extension`` vaut « pdf » ou « html »."""

    contenu: bytes
    extension: str


def _browser_candidates() -> list[str]:
    """Navigateurs Chromium capables d'imprimer un HTML en PDF (repli Windows)."""
    candidates: list[str] = []
    configured = os.getenv("PDF_BROWSER_PATH", "").strip()
    if configured:
        candidates.append(configured)

    if os.name == "nt":
        for base in (
            os.getenv("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
            os.getenv("PROGRAMFILES", r"C:\Program Files"),
            os.getenv("LOCALAPPDATA", ""),
        ):
            if not base:
                continue
            candidates.extend(
                [
                    os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                    os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                ]
            )

    for executable in (
        "msedge",
        "microsoft-edge",
        "google-chrome",
        "chrome",
        "chromium",
        "chromium-browser",
    ):
        found = shutil.which(executable)
        if found:
            candidates.append(found)

    # Conserve l'ordre tout en supprimant les doublons.
    return list(dict.fromkeys(candidates))


def _imprimer_en_pdf(html: str) -> bytes | None:
    """Convertit la page en PDF, ou renvoie ``None`` si ce n'est pas possible."""
    browser = next((path for path in _browser_candidates() if Path(path).exists()), None)
    if browser is None:
        return None

    # Sous Windows, le navigateur peut garder un fichier ouvert un court instant
    # après sa fermeture : cela ne doit pas faire échouer le téléchargement.
    with tempfile.TemporaryDirectory(
        prefix="bon-", ignore_cleanup_errors=True
    ) as temp_dir:
        html_path = Path(temp_dir) / "bon.html"
        pdf_path = Path(temp_dir) / "bon.pdf"
        html_path.write_text(html, encoding="utf-8")
        command = [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--user-data-dir={Path(temp_dir) / 'profile'}",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        try:
            subprocess.run(command, check=False, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Le navigateur n'a pas pu créer le bon PDF : %s", exc)
            return None
        return (pdf_path.read_bytes() or None) if pdf_path.exists() else None


def _creer_bon(template_name: str, context: dict) -> Bon:
    """Crée le bon en PDF, ou en HTML imprimable si aucun navigateur ne marche."""
    html = render_to_string(template_name, context)

    # On patiente un peu si d'autres bons sont en cours, puis on préfère
    # prévenir l'utilisateur plutôt que bloquer le serveur pour tout le monde.
    if not _places.acquire(timeout=settings.PDF_ATTENTE_SECONDES):
        raise ServiceOccupeError(
            "Trop de bons sont en cours de création. "
            "Réessayez dans quelques secondes.",
            code="generation_bon_occupee",
        )
    try:
        pdf = _imprimer_en_pdf(html)
    finally:
        _places.release()

    if pdf is None:
        logger.warning("PDF impossible : le bon est fourni en HTML.")
        return Bon(contenu=html.encode("utf-8"), extension="html")
    return Bon(contenu=pdf, extension="pdf")


def generer_bon_affectation(affectation_id: int) -> Bon:
    """Crée le document d'un bon d'affectation."""
    affectation = bons_affectation().get(pk=affectation_id)
    return _creer_bon("inventory/bon_affectation.html", {"affectation": affectation})


def generer_bon_dotation(dotation_id: int) -> Bon:
    """Crée le document d'un bon de dotation."""
    dotation = bons_dotation().get(pk=dotation_id)
    return _creer_bon("inventory/bon_dotation.html", {"dotation": dotation})
