"""Alertes « numéro de série SNMP incohérent » et leurs corrections."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_ipv46_address
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.catalog.models import Investissement
from apps.core.exceptions import BusinessLogicError
from apps.organization.models import Employe

from ..models import NotificationAlerte
from ._commun import _assert_peut_corriger_snmp


def resoudre_alertes_incoherence(investissement: Investissement) -> int:
    """Clôt les alertes « numéro de série incohérent » encore ouvertes."""
    return NotificationAlerte.objects.filter(
        investissement=investissement,
        type_notification=NotificationAlerte.TypeNotification.INCOHERENCE_SERIE_SNMP,
        est_resolue=False,
    ).update(
        est_resolue=True,
        est_lue=True,
        date_resolution=timezone.now(),
        updated_at=timezone.now(),
    )


@transaction.atomic
def corriger_fiche_snmp(
    *,
    operateur: Employe,
    investissement: Investissement,
    numero_serie: str | None = None,
) -> Investissement:
    """Corrige le numéro de série de la fiche avec la série lue par SNMP."""
    _assert_peut_corriger_snmp(operateur)
    locked = Investissement.objects.select_for_update().get(pk=investissement.pk)

    valeur = (numero_serie or "").strip()
    if not valeur:
        notification = (
            NotificationAlerte.objects.filter(
                investissement=locked,
                type_notification=NotificationAlerte.TypeNotification.INCOHERENCE_SERIE_SNMP,
                est_resolue=False,
            )
            .order_by("-updated_at", "-id")
            .first()
        )
        if notification is not None:
            valeur = str(
                (notification.donnees or {}).get("numero_serie_lu") or ""
            ).strip()
    if not valeur:
        raise BusinessLogicError(
            "Renseignez le numéro de série à appliquer à la fiche.",
            code="numero_serie_obligatoire",
        )
    if len(valeur) > 100:
        raise BusinessLogicError(
            "Le numéro de série ne peut pas dépasser 100 caractères.",
            code="numero_serie_invalide",
        )

    doublon = BusinessLogicError(
        "Ce numéro de série est déjà attribué à un autre équipement.",
        code="numero_serie_doublon",
    )
    if (
        Investissement.objects.filter(numero_serie=valeur)
        .exclude(pk=locked.pk)
        .exists()
    ):
        raise doublon

    locked.numero_serie = valeur
    try:
        locked.save(update_fields=["numero_serie", "updated_at"])
    except IntegrityError as exc:  # pragma: no cover - course entre requêtes
        raise doublon from exc
    resoudre_alertes_incoherence(locked)
    return locked


@transaction.atomic
def changer_adresse_ip_snmp(
    *,
    operateur: Employe,
    investissement: Investissement,
    adresse_ip: str,
) -> Investissement:
    """Change l'adresse IP SNMP d'un équipement depuis une alerte d'incohérence."""
    _assert_peut_corriger_snmp(operateur)
    ip = (adresse_ip or "").strip()
    if not ip:
        raise BusinessLogicError(
            "L'adresse IP est obligatoire.",
            code="adresse_ip_obligatoire",
        )
    try:
        validate_ipv46_address(ip)
    except DjangoValidationError as exc:
        raise BusinessLogicError(
            "L'adresse IP fournie n'est pas valide.",
            code="adresse_ip_invalide",
        ) from exc

    locked = Investissement.objects.select_for_update().get(pk=investissement.pk)
    if (
        Investissement.objects.filter(adresse_ip=ip)
        .exclude(pk=locked.pk)
        .exists()
    ):
        raise BusinessLogicError(
            "Cette adresse IP est déjà attribuée à un autre équipement.",
            code="adresse_ip_doublon",
        )

    locked.adresse_ip = ip
    locked.save(update_fields=["adresse_ip", "updated_at"])
    resoudre_alertes_incoherence(locked)
    return locked
