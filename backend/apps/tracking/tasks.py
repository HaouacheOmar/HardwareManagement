"""Tâche planifiée du suivi d'exploitation (voir ``CELERY_BEAT_SCHEDULE``)."""

from __future__ import annotations

from celery import shared_task

from . import snmp
from .models import LectureSNMP


@shared_task(name="tracking.lire_compteurs_snmp")
def lire_compteurs_snmp() -> dict:
    """Lit par SNMP le compteur de tous les équipements supervisés."""
    lectures = list(snmp.lire_compteurs(snmp.equipements_supervises()))
    succes = sum(
        lecture.statut == LectureSNMP.Statut.SUCCES for lecture in lectures
    )
    return {
        "total": len(lectures),
        "succes": succes,
        "echecs": len(lectures) - succes,
    }
