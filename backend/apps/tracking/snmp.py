"""Lectures SNMP des compteurs d'impression.

Ce module encapsule la dépendance ``pysnmp`` : le reste de l'application ne
manipule que des objets Django (``LectureSNMP``). Chaque tentative — réussie
ou non — est enregistrée afin de conserver une piste d'audit.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from django.conf import settings

from apps.catalog.models import Investissement

from .models import LectureSNMP

# Printer MIB (RFC 3805) : compteur total et numéro de série constructeur.
OID_COMPTEUR_STANDARD = "1.3.6.1.2.1.43.10.2.1.4.1.1"
OID_SERIE_STANDARD = "1.3.6.1.2.1.43.5.1.1.17"

TIMEOUT_PAR_DEFAUT = 2.0
RETRIES_PAR_DEFAUT = 1


@dataclass(frozen=True)
class ResultatLecture:
    """Résultat brut d'une interrogation SNMP, avant persistance."""

    statut: str
    compteur: int | None
    numero_serie_lu: str
    message: str
    duree_ms: int


def _valeur_texte(valeur) -> str:
    """Convertit une valeur SNMP en texte comparable (OctetString, etc.)."""
    try:
        return bytes(valeur).decode("utf-8", errors="replace").strip().strip('"')
    except (TypeError, ValueError):
        return str(valeur).strip().strip('"')


def _normaliser_serie(valeur: str) -> str:
    return "".join((valeur or "").split()).upper()


def _message_erreur(err_indication) -> str:
    texte = str(err_indication).strip()
    if "timeout" in texte.lower():
        return "Aucune réponse SNMP reçue avant le délai d'attente."
    return texte or "Erreur SNMP inconnue."


async def _interroger_async(
    *,
    adresse_ip: str,
    port: int,
    community: str,
    oid_compteur: str,
    oid_serie: str,
    timeout: float,
    retries: int,
    numero_serie_attendu: str | None,
) -> ResultatLecture:
    from pysnmp.hlapi.v3arch.asyncio import (
        CommunityData,
        ContextData,
        EndOfMibView,
        NoSuchInstance,
        NoSuchObject,
        ObjectIdentity,
        ObjectType,
        SnmpEngine,
        UdpTransportTarget,
        get_cmd,
    )

    debut = time.monotonic()
    engine = SnmpEngine()
    transport = await UdpTransportTarget.create(
        (adresse_ip, port), timeout=timeout, retries=retries
    )
    err_indication, err_status, err_index, var_binds = await get_cmd(
        engine,
        CommunityData(community, mpModel=1),
        transport,
        ContextData(),
        ObjectType(ObjectIdentity(oid_compteur)),
        ObjectType(ObjectIdentity(oid_serie)),
    )
    duree_ms = int((time.monotonic() - debut) * 1000)

    if err_indication:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message=_message_erreur(err_indication),
            duree_ms=duree_ms,
        )

    if err_status:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message=(
                f"L'agent SNMP a répondu par une erreur : {err_status} "
                f"(variable n°{err_index})."
            ),
            duree_ms=duree_ms,
        )

    compteur: int | None = None
    numero_serie_lu = ""
    for var_bind in var_binds:
        oid = str(var_bind[0])
        valeur = var_bind[1]
        if isinstance(valeur, (NoSuchInstance, NoSuchObject, EndOfMibView)):
            continue
        if oid.startswith(oid_compteur):
            try:
                compteur = int(valeur)
            except (TypeError, ValueError):
                return ResultatLecture(
                    statut=LectureSNMP.Statut.ECHEC,
                    compteur=None,
                    numero_serie_lu="",
                    message="La valeur du compteur SNMP n'est pas un entier.",
                    duree_ms=duree_ms,
                )
        elif oid.startswith(oid_serie):
            numero_serie_lu = _valeur_texte(valeur)

    if compteur is None:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu=numero_serie_lu,
            message=(
                "L'imprimante n'expose pas le compteur attendu "
                f"({oid_compteur})."
            ),
            duree_ms=duree_ms,
        )

    attendu = _normaliser_serie(numero_serie_attendu or "")
    lu = _normaliser_serie(numero_serie_lu)
    if attendu and lu and attendu != lu:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu=numero_serie_lu,
            message=(
                "IP incohérente : l'imprimante interrogée déclare le numéro "
                f"de série « {numero_serie_lu} », alors que la fiche attend "
                f"« {numero_serie_attendu} »."
            ),
            duree_ms=duree_ms,
        )

    return ResultatLecture(
        statut=LectureSNMP.Statut.SUCCES,
        compteur=compteur,
        numero_serie_lu=numero_serie_lu,
        message="",
        duree_ms=duree_ms,
    )


def _enregistrer(
    *,
    investissement: Investissement,
    resultat: ResultatLecture,
    source: str,
) -> LectureSNMP:
    return LectureSNMP.objects.create(
        investissement=investissement,
        compteur=resultat.compteur,
        numero_serie_lu=resultat.numero_serie_lu,
        statut=resultat.statut,
        message=resultat.message,
        source=source,
    )


def _echec(
    *,
    investissement: Investissement,
    message: str,
    source: str,
) -> LectureSNMP:
    return _enregistrer(
        investissement=investissement,
        resultat=ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message=message,
            duree_ms=0,
        ),
        source=source,
    )


def lire_compteur(
    *,
    investissement: Investissement,
    source: str = LectureSNMP.Source.MANUEL,
) -> LectureSNMP:
    """Interroge une imprimante et enregistre la lecture (succès ou échec)."""
    if not investissement.snmp_actif:
        return _echec(
            investissement=investissement,
            message="La supervision SNMP n'est pas activée pour cet équipement.",
            source=source,
        )

    if not investissement.adresse_ip:
        return _echec(
            investissement=investissement,
            message="Aucune adresse IP n'est renseignée pour cet équipement.",
            source=source,
        )

    if investissement.snmp_version != "v2c":
        return _echec(
            investissement=investissement,
            message=(
                "Seule la version SNMP v2c est prise en charge pour le moment."
            ),
            source=source,
        )

    community = (
        investissement.snmp_community
        or getattr(settings, "SNMP_DEFAULT_COMMUNITY", "public")
    )
    oid_compteur = (
        investissement.snmp_oid_compteur or OID_COMPTEUR_STANDARD
    )
    timeout = float(getattr(settings, "SNMP_TIMEOUT", TIMEOUT_PAR_DEFAUT))
    retries = int(getattr(settings, "SNMP_RETRIES", RETRIES_PAR_DEFAUT))

    try:
        resultat = asyncio.run(
            _interroger_async(
                adresse_ip=str(investissement.adresse_ip),
                port=investissement.snmp_port or 161,
                community=community,
                oid_compteur=oid_compteur,
                oid_serie=OID_SERIE_STANDARD,
                timeout=timeout,
                retries=retries,
                numero_serie_attendu=investissement.numero_serie,
            )
        )
    except ModuleNotFoundError:  # dépendance pysnmp absente de l'environnement
        resultat = ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message=(
                "La bibliothèque pysnmp n'est pas installée sur le serveur. "
                "Installez-la avec « pip install pysnmp »."
            ),
            duree_ms=0,
        )
    except Exception as exc:  # noqa: BLE001 - on journalise l'échec brut
        resultat = ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message=f"Erreur SNMP : {exc}",
            duree_ms=0,
        )

    return _enregistrer(
        investissement=investissement,
        resultat=resultat,
        source=source,
    )


def lire_tous_les_compteurs(
    *, source: str = LectureSNMP.Source.PLANIFIE
) -> list[LectureSNMP]:
    """Interroge tous les équipements supervisables (traitement séquentiel)."""
    equipements = (
        Investissement.objects.filter(snmp_actif=True)
        .exclude(adresse_ip__isnull=True)
        .order_by("code_inventaire")
    )
    return [
        lire_compteur(investissement=equipement, source=source)
        for equipement in equipements
    ]


def derniere_lecture_reussie(
    *, investissement: Investissement
) -> LectureSNMP | None:
    """Dernière lecture SNMP réussie d'un équipement, ou ``None``."""
    return (
        LectureSNMP.objects.filter(
            investissement=investissement,
            statut=LectureSNMP.Statut.SUCCES,
        )
        .order_by("-date_lecture", "-id")
        .first()
    )
