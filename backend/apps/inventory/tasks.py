"""Tâches asynchrones Celery liées aux mouvements de stock."""

from __future__ import annotations

import logging
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.db.models import F
from django.template.loader import render_to_string

from apps.catalog.models import TypeConsommable, TypeInvestissement

logger = logging.getLogger(__name__)


def _render_document(*, template_name: str, context: dict, filename: str) -> str:
    """Rend un bon au format PDF, avec repli HTML si WeasyPrint est indisponible.

    L'absence des bibliothèques natives de WeasyPrint ne doit jamais faire
    échouer la tâche : le bordereau HTML reste consultable et imprimable.
    """
    html = render_to_string(template_name, context)
    output_dir = Path(settings.MEDIA_ROOT) / "bons"
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        from weasyprint import HTML
    except Exception:  # pragma: no cover - dépend des bibliothèques système
        html_path = output_dir / f"{filename}.html"
        html_path.write_text(html, encoding="utf-8")
        logger.warning(
            "WeasyPrint indisponible : bordereau HTML généré à la place (%s).",
            html_path,
        )
        return str(html_path)

    pdf_path = output_dir / f"{filename}.pdf"
    HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf(str(pdf_path))
    return str(pdf_path)


@shared_task
def generer_bon_affectation_pdf(affectation_id: int) -> str:
    """Génère le bordereau PDF d'un bon d'affectation."""
    from apps.inventory.models import Affectation

    affectation = (
        Affectation.objects.select_related(
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
            "employe_transmetteur",
        )
        .prefetch_related(
            "lignes__investissement__type_investissement",
        )
        .get(pk=affectation_id)
    )

    return _render_document(
        template_name="inventory/bon_affectation.html",
        context={"affectation": affectation},
        filename=f"affectation-{affectation_id}",
    )


@shared_task
def generer_bon_dotation_pdf(dotation_id: int) -> str:
    """Génère le bordereau PDF d'un bon de dotation."""
    from apps.inventory.models import Dotation

    dotation = (
        Dotation.objects.select_related(
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
            "employe_transmetteur",
        )
        .prefetch_related(
            "lignes__type_consommable",
            "attributions__consommable__type_consommable",
        )
        .get(pk=dotation_id)
    )

    return _render_document(
        template_name="inventory/bon_dotation.html",
        context={"dotation": dotation},
        filename=f"dotation-{dotation_id}",
    )


@shared_task
def alerter_stock_critique() -> list[dict]:
    """Recense les fiches catalogue dont le stock atteint le seuil d'alerte."""
    investissements = TypeInvestissement.objects.filter(
        seuil_alerte__gt=0,
        quantite_stock_actuelle__lte=F("seuil_alerte"),
    )
    consommables = TypeConsommable.objects.filter(
        seuil_alerte__gt=0,
        quantite_stock_actuelle__lte=F("seuil_alerte"),
    )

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
