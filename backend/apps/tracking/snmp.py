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

from apps.catalog.models import Investissement, TypeInvestissement

from .models import LectureSNMP, NotificationAlerte

# Printer MIB (RFC 3805) : compteur total et numéro de série constructeur.
OID_COMPTEUR_STANDARD = "1.3.6.1.2.1.43.10.2.1.4.1.1"
OID_SERIE_STANDARD = "1.3.6.1.2.1.43.5.1.1.17"
# MIB-II (RFC 1213) : description et nom système pour tout équipement réseau SNMP.
OID_SYS_DESCR = "1.3.6.1.2.1.1.1.0"
OID_SYS_NAME = "1.3.6.1.2.1.1.5.0"

TIMEOUT_PAR_DEFAUT = 2.0
RETRIES_PAR_DEFAUT = 1
CODE_ERREUR_SERIE_INCOHERENTE = "numero_serie_incoherent"


@dataclass(frozen=True)
class ResultatLecture:
    """Résultat brut d'une interrogation SNMP, avant persistance."""

    statut: str
    compteur: int | None
    numero_serie_lu: str
    message: str
    duree_ms: int
    code_erreur: str = ""
    numero_serie_attendu: str = ""


@dataclass(frozen=True)
class ResultatTestSNMP:
    """Résultat d'un test de connectivité SNMP, sans persistance en base."""

    statut: str
    message: str
    duree_ms: int
    compteur: int | None = None
    numero_serie_lu: str = ""
    sys_descr: str = ""
    sys_name: str = ""
    code_erreur: str = ""
    numero_serie_attendu: str = ""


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
    version: str,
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

    # mpModel 0 = SNMPv1, 1 = SNMPv2c.
    mp_model = 0 if version == "v1" else 1
    debut = time.monotonic()
    engine = SnmpEngine()
    transport = await UdpTransportTarget.create(
        (adresse_ip, port), timeout=timeout, retries=retries
    )
    authentification = CommunityData(community, mpModel=mp_model)

    async def requete(oids: tuple[str, ...]):
        return await get_cmd(
            engine,
            authentification,
            transport,
            ContextData(),
            *[ObjectType(ObjectIdentity(oid)) for oid in oids],
        )

    def duree_ms() -> int:
        return int((time.monotonic() - debut) * 1000)

    def echec(message: str) -> ResultatLecture:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu="",
            message=message,
            duree_ms=duree_ms(),
        )

    err_indication, err_status, err_index, var_binds = await requete(
        (oid_compteur, oid_serie)
    )

    if err_indication:
        return echec(_message_erreur(err_indication))

    if err_status:
        # En SNMPv1, une seule variable absente fait échouer toute la requête
        # (noSuchName). On relit alors le compteur et la série séparément.
        counter_binds = ()
        for candidat in (oid_compteur, f"{oid_compteur}.1"):
            (
                err_indication,
                err_status,
                err_index,
                counter_binds,
            ) = await requete((candidat,))
            if err_indication:
                return echec(_message_erreur(err_indication))
            if not err_status:
                break
        else:
            return echec(
                "L'imprimante n'expose pas le compteur attendu "
                f"({oid_compteur})."
            )

        serie_binds = ()
        for candidat in (f"{oid_serie}.1", oid_serie, f"{oid_serie}.0"):
            (
                err_indication,
                err_status,
                err_index,
                serie_binds,
            ) = await requete((candidat,))
            if not err_indication and not err_status:
                break
            serie_binds = ()

        var_binds = tuple(counter_binds) + tuple(serie_binds)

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
                    duree_ms=duree_ms(),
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
            duree_ms=duree_ms(),
        )

    attendu = _normaliser_serie(numero_serie_attendu or "")
    lu = _normaliser_serie(numero_serie_lu)
    if attendu and lu and attendu != lu:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC,
            compteur=None,
            numero_serie_lu=numero_serie_lu,
            message=(
                "IP incohérente : numéro de série incohérent — l'imprimante "
                f"interrogée déclare la série « {numero_serie_lu} », alors "
                f"que la fiche attend « {numero_serie_attendu} »."
            ),
            duree_ms=duree_ms(),
            code_erreur=CODE_ERREUR_SERIE_INCOHERENTE,
            numero_serie_attendu=numero_serie_attendu or "",
        )

    return ResultatLecture(
        statut=LectureSNMP.Statut.SUCCES,
        compteur=compteur,
        numero_serie_lu=numero_serie_lu,
        message="",
        duree_ms=duree_ms(),
    )


async def _tester_mib2_async(
    *,
    adresse_ip: str,
    port: int,
    community: str,
    version: str,
    timeout: float,
    retries: int,
) -> ResultatTestSNMP:
    """Vérifie la communication SNMP via les OID standards MIB-II (sysDescr/sysName)."""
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

    mp_model = 0 if version == "v1" else 1
    debut = time.monotonic()
    engine = SnmpEngine()
    transport = await UdpTransportTarget.create(
        (adresse_ip, port), timeout=timeout, retries=retries
    )
    authentification = CommunityData(community, mpModel=mp_model)

    def duree_ms() -> int:
        return int((time.monotonic() - debut) * 1000)

    def echec(message: str) -> ResultatTestSNMP:
        return ResultatTestSNMP(
            statut=LectureSNMP.Statut.ECHEC,
            message=message,
            duree_ms=duree_ms(),
        )

    err_indication, err_status, _, var_binds = await get_cmd(
        engine,
        authentification,
        transport,
        ContextData(),
        ObjectType(ObjectIdentity(OID_SYS_DESCR)),
        ObjectType(ObjectIdentity(OID_SYS_NAME)),
    )
    if err_indication:
        return echec(_message_erreur(err_indication))

    if err_status:
        err_indication, err_status, _, var_binds = await get_cmd(
            engine,
            authentification,
            transport,
            ContextData(),
            ObjectType(ObjectIdentity(OID_SYS_DESCR)),
        )
        if err_indication:
            return echec(_message_erreur(err_indication))
        if err_status:
            return echec(
                "L'équipement ne répond pas aux requêtes SNMP standard (MIB-II)."
            )

    sys_descr = ""
    sys_name = ""
    for var_bind in var_binds:
        oid = str(var_bind[0])
        valeur = var_bind[1]
        if isinstance(valeur, (NoSuchInstance, NoSuchObject, EndOfMibView)):
            continue
        if oid.startswith(OID_SYS_DESCR):
            sys_descr = _valeur_texte(valeur)
        elif oid.startswith(OID_SYS_NAME):
            sys_name = _valeur_texte(valeur)

    if not sys_descr and not sys_name:
        return echec(
            "L'équipement n'a renvoyé aucune information SNMP exploitable."
        )

    return ResultatTestSNMP(
        statut=LectureSNMP.Statut.SUCCES,
        message="Connexion SNMP établie : l'équipement répond sur le réseau.",
        duree_ms=duree_ms(),
        sys_descr=sys_descr,
        sys_name=sys_name,
    )


def _enregistrer_notification_incoherence(
    *,
    investissement: Investissement,
    lecture: LectureSNMP,
    resultat: ResultatLecture,
) -> None:
    """Crée ou réactive l'alerte unique de l'équipement (déduplication)."""
    attendu = resultat.numero_serie_attendu or investissement.numero_serie or ""
    try:
        designation = investissement.type_investissement.designation
    except Exception:  # noqa: BLE001 - relation non chargée / absente
        designation = ""
    donnees = {
        "code_erreur": resultat.code_erreur,
        "investissement_id": investissement.pk,
        "code_inventaire": investissement.code_inventaire,
        "designation": designation,
        "adresse_ip": str(investissement.adresse_ip or ""),
        "numero_serie_lu": resultat.numero_serie_lu,
        "numero_serie_attendu": attendu,
        "lecture_snmp_id": lecture.pk,
        "actions": [
            {"code": "corriger_fiche", "libelle": "Corriger la fiche"},
            {"code": "changer_adresse_ip", "libelle": "Changer l'adresse IP"},
        ],
    }
    NotificationAlerte.objects.update_or_create(
        investissement=investissement,
        type_notification=NotificationAlerte.TypeNotification.INCOHERENCE_SERIE_SNMP,
        defaults={
            "niveau": NotificationAlerte.Niveau.AVERTISSEMENT,
            "titre": "Numéro de série SNMP incohérent",
            "message": resultat.message,
            "donnees": donnees,
            "est_lue": False,
            "est_resolue": False,
            "date_resolution": None,
        },
    )


def _enregistrer(
    *,
    investissement: Investissement,
    resultat: ResultatLecture,
    source: str,
) -> LectureSNMP:
    lecture = LectureSNMP.objects.create(
        investissement=investissement,
        compteur=resultat.compteur,
        numero_serie_lu=resultat.numero_serie_lu,
        statut=resultat.statut,
        message=resultat.message,
        code_erreur=resultat.code_erreur,
        numero_serie_attendu=resultat.numero_serie_attendu,
        source=source,
    )
    if resultat.code_erreur == CODE_ERREUR_SERIE_INCOHERENTE:
        _enregistrer_notification_incoherence(
            investissement=investissement,
            lecture=lecture,
            resultat=resultat,
        )
    return lecture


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


def _executer_snmp(coro, fallback_cls):
    """Exécute une coroutine SNMP et capture les erreurs système ou de dépendance."""
    try:
        return asyncio.run(coro)
    except ModuleNotFoundError:  # dépendance pysnmp absente de l'environnement
        return fallback_cls(
            statut=LectureSNMP.Statut.ECHEC,
            message=(
                "La bibliothèque pysnmp n'est pas installée sur le serveur. "
                "Installez-la avec « pip install pysnmp »."
            ),
            duree_ms=0,
        )
    except Exception as exc:  # noqa: BLE001 - on journalise l'échec brut
        return fallback_cls(
            statut=LectureSNMP.Statut.ECHEC,
            message=f"Erreur SNMP : {exc}",
            duree_ms=0,
        )


def _parametres_snmp_defaut():
    timeout = float(getattr(settings, "SNMP_TIMEOUT", TIMEOUT_PAR_DEFAUT))
    retries = int(getattr(settings, "SNMP_RETRIES", RETRIES_PAR_DEFAUT))
    default_community = getattr(settings, "SNMP_DEFAULT_COMMUNITY", "public")
    return timeout, retries, default_community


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

    if investissement.snmp_version not in ("v1", "v2c"):
        return _echec(
            investissement=investissement,
            message=(
                "Seules les versions SNMP v1 et v2c sont prises en charge "
                "pour le moment."
            ),
            source=source,
        )

    timeout, retries, default_community = _parametres_snmp_defaut()
    community = investissement.snmp_community or default_community
    oid_compteur = (
        investissement.snmp_oid_compteur or OID_COMPTEUR_STANDARD
    )

    resultat = _executer_snmp(
        _interroger_async(
            adresse_ip=str(investissement.adresse_ip),
            port=investissement.snmp_port or 161,
            community=community,
            version=investissement.snmp_version,
            oid_compteur=oid_compteur,
            oid_serie=OID_SERIE_STANDARD,
            timeout=timeout,
            retries=retries,
            numero_serie_attendu=investissement.numero_serie,
        ),
        lambda *, statut, message, duree_ms: ResultatLecture(
            statut=statut,
            compteur=None,
            numero_serie_lu="",
            message=message,
            duree_ms=duree_ms,
        ),
    )

    return _enregistrer(
        investissement=investissement,
        resultat=resultat,
        source=source,
    )


def tester_connexion(
    *,
    investissement: Investissement,
    adresse_ip: str | None,
    port: int | None = None,
    version: str | None = None,
    community: str = "",
    oid_compteur: str | None = None,
) -> ResultatTestSNMP:
    """Teste la communication SNMP avec un équipement sans journaliser en base."""
    if not adresse_ip:
        return ResultatTestSNMP(
            statut=LectureSNMP.Statut.ECHEC,
            message="Renseignez une adresse IP pour tester la connexion SNMP.",
            duree_ms=0,
        )

    version_effective = version or investissement.snmp_version or "v2c"
    if version_effective not in ("v1", "v2c"):
        return ResultatTestSNMP(
            statut=LectureSNMP.Statut.ECHEC,
            message=(
                "Seules les versions SNMP v1 et v2c sont prises en charge "
                "pour le moment."
            ),
            duree_ms=0,
        )

    timeout, retries, default_community = _parametres_snmp_defaut()
    port_effectif = port or investissement.snmp_port or 161
    community_effective = (
        community.strip()
        or investissement.snmp_community
        or default_community
    )
    oid_effectif = (
        (
            oid_compteur
            if oid_compteur is not None
            else investissement.snmp_oid_compteur
        )
        or ""
    ).strip()

    est_imprimante = (
        investissement.type_investissement.categorie
        == TypeInvestissement.Categorie.IMPRIMANTE
    )

    if est_imprimante or oid_effectif:
        resultat = _executer_snmp(
            _interroger_async(
                adresse_ip=str(adresse_ip),
                port=port_effectif,
                community=community_effective,
                version=version_effective,
                oid_compteur=oid_effectif or OID_COMPTEUR_STANDARD,
                oid_serie=OID_SERIE_STANDARD,
                timeout=timeout,
                retries=retries,
                numero_serie_attendu=investissement.numero_serie,
            ),
            lambda *, statut, message, duree_ms: ResultatLecture(
                statut=statut,
                compteur=None,
                numero_serie_lu="",
                message=message,
                duree_ms=duree_ms,
            ),
        )
        return ResultatTestSNMP(
            statut=resultat.statut,
            message=(
                "Connexion SNMP établie : l'équipement répond et expose son compteur."
                if resultat.statut == LectureSNMP.Statut.SUCCES
                else resultat.message
            ),
            duree_ms=resultat.duree_ms,
            compteur=resultat.compteur,
            numero_serie_lu=resultat.numero_serie_lu,
            code_erreur=resultat.code_erreur,
            numero_serie_attendu=resultat.numero_serie_attendu,
        )

    return _executer_snmp(
        _tester_mib2_async(
            adresse_ip=str(adresse_ip),
            port=port_effectif,
            community=community_effective,
            version=version_effective,
            timeout=timeout,
            retries=retries,
        ),
        ResultatTestSNMP,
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
