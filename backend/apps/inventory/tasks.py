"""Tâches asynchrones Celery liées aux mouvements de stock."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.db.models import F, Prefetch
from django.template.loader import render_to_string

from apps.catalog.models import TypeConsommable, TypeInvestissement

logger = logging.getLogger(__name__)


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


def _render_pdf_with_browser(html: str, pdf_path: Path) -> bool:
    """Convertit le bordereau HTML en PDF via un navigateur Chromium headless."""
    browser = next((path for path in _browser_candidates() if Path(path).exists()), None)
    if browser is None:
        return False

    with tempfile.TemporaryDirectory() as temp_dir:
        html_path = Path(temp_dir) / "bon.html"
        html_path.write_text(html, encoding="utf-8")
        profile_dir = Path(temp_dir) / "profile"

        pdf_path.unlink(missing_ok=True)
        command = [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--user-data-dir={profile_dir}",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        try:
            subprocess.run(
                command,
                check=False,
                capture_output=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Repli navigateur impossible pour le bon PDF : %s", exc)
            pdf_path.unlink(missing_ok=True)
            return False

    if pdf_path.exists() and pdf_path.stat().st_size > 0:
        return True
    pdf_path.unlink(missing_ok=True)
    return False


def _render_document(*, template_name: str, context: dict, filename: str) -> str:
    """Rend un bon au format PDF via un navigateur Chromium headless.

    Edge ou Chrome est utilisé en mode headless pour imprimer le HTML en PDF.
    En dernier recours, le bordereau HTML reste consultable et imprimable.
    """
    html = render_to_string(template_name, context)
    output_dir = Path(settings.MEDIA_ROOT) / "bons"
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = output_dir / f"{filename}.pdf"
    pdf_path.unlink(missing_ok=True)

    if _render_pdf_with_browser(html, pdf_path):
        return str(pdf_path)

    html_path = output_dir / f"{filename}.html"
    html_path.write_text(html, encoding="utf-8")
    logger.warning(
        "Aucun moteur PDF disponible : bordereau HTML généré à la place (%s).",
        html_path,
    )
    return str(html_path)


@shared_task
def generer_bon_affectation_pdf(affectation_id: int) -> str:
    """Génère le bordereau PDF d'un bon d'affectation."""
    from apps.inventory.models import Affectation, LigneAffectation

    affectation = (
        Affectation.objects.select_related(
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
        )
        .prefetch_related(
            Prefetch(
                "lignes",
                queryset=LigneAffectation.objects.select_related(
                    "investissement__type_investissement"
                ),
            ),
        )
        .get(pk=affectation_id)
    )

    return _render_document(
        template_name="inventory/bon_affectation.html",
        context={"affectation": affectation},
        filename=f"bon-affectation-{affectation_id}",
    )


@shared_task
def generer_bon_dotation_pdf(dotation_id: int) -> str:
    """Génère le bordereau PDF d'un bon de dotation."""
    from apps.inventory.models import (
        AttributionConsommable,
        Dotation,
        LigneDotation,
    )

    dotation = (
        Dotation.objects.select_related(
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
        )
        .prefetch_related(
            Prefetch(
                "lignes",
                queryset=LigneDotation.objects.select_related("type_consommable"),
            ),
            Prefetch(
                "attributions",
                queryset=AttributionConsommable.objects.select_related(
                    "consommable__type_consommable"
                ),
            ),
        )
        .get(pk=dotation_id)
    )

    return _render_document(
        template_name="inventory/bon_dotation.html",
        context={"dotation": dotation},
        filename=f"bon-dotation-{dotation_id}",
    )


@shared_task
def alerter_stock_critique() -> list[dict]:
    """Recense les fiches catalogue dont le stock atteint le seuil d'alerte."""
    champs_alerte = ("pk", "designation", "quantite_stock_actuelle", "seuil_alerte")
    investissements = TypeInvestissement.objects.filter(
        seuil_alerte__gt=0,
        quantite_stock_actuelle__lte=F("seuil_alerte"),
    ).only(*champs_alerte)
    consommables = TypeConsommable.objects.filter(
        seuil_alerte__gt=0,
        quantite_stock_actuelle__lte=F("seuil_alerte"),
    ).only(*champs_alerte)

    alertes = [
        {
            "categorie": "INVESTISSEMENT",
            "id": fiche.pk,
            "designation": fiche.designation,
            "stock": fiche.quantite_stock_actuelle,
            "seuil": fiche.seuil_alerte,
        }
        for fiche in investissements
    ]
    alertes.extend(
        {
            "categorie": "CONSOMMABLE",
            "id": fiche.pk,
            "designation": fiche.designation,
            "stock": fiche.quantite_stock_actuelle,
            "seuil": fiche.seuil_alerte,
        }
        for fiche in consommables
    )

    for alerte in alertes:
        logger.warning(
            "Stock critique %(categorie)s %(designation)s : %(stock)s / seuil %(seuil)s.",
            alerte,
        )
    return alertes
