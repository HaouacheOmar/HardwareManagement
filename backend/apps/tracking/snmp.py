"""Lectures SNMP des compteurs d'impression.

Ce module encapsule la dépendance ``pysnmp`` : le reste de l'application ne
manipule que des objets Django (``LectureSNMP``). Chaque tentative — réussie
ou non — est enregistrée afin de conserver une piste d'audit.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from django.conf import settings
from django.db.models import QuerySet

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
    message: str
    duree_ms: int
    compteur: int | None = None
    numero_serie_lu: str = ""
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
        # Une mauvaise version ou communauté ne renvoie pas d'erreur : l'appareil se tait.
        return (
            "Aucune réponse SNMP reçue avant le délai d'attente. Vérifiez l'adresse IP et "
            "la communauté, ou essayez une autre version SNMP (v1 ou v2c)."
        )
    return texte or "Erreur SNMP inconnue."


class _ErreurSnmp(Exception):
    """L'équipement n'a pas répondu ; le message est destiné à l'utilisateur."""


class _SessionSnmp:
    """Dialogue SNMP avec un seul équipement.

    Cette classe cache les détails de ``pysnmp`` : vous demandez des OID, elle
    renvoie leurs valeurs. À utiliser avec ``async with``.
    """

    def __init__(self, *, adresse_ip, port, community, version, timeout, retries):
        # Import local : sans pysnmp, seul le SNMP est en panne, pas le serveur.
        from pysnmp.hlapi.v3arch import asyncio as hlapi

        self._hlapi = hlapi
        self._adresse = (adresse_ip, port)
        self._delais = {"timeout": timeout, "retries": retries}
        # mpModel 0 = SNMPv1, 1 = SNMPv2c.
        self._authentification = hlapi.CommunityData(
            community, mpModel=0 if version == "v1" else 1
        )
        self._debut = time.monotonic()

    async def __aenter__(self) -> _SessionSnmp:
        self._engine = self._hlapi.SnmpEngine()
        self._transport = await self._hlapi.UdpTransportTarget.create(
            self._adresse, **self._delais
        )
        return self

    async def __aexit__(self, *_exc) -> None:
        self._engine.close_dispatcher()

    def duree_ms(self) -> int:
        return int((time.monotonic() - self._debut) * 1000)

    async def lire(self, *oids: str) -> list[tuple[str, object]] | None:
        """Lit des OID et renvoie des couples (oid, valeur).

        Renvoie ``None`` si l'équipement refuse la demande et lève
        ``_ErreurSnmp`` s'il ne répond pas. Les OID absents sont ignorés.
        """
        hlapi = self._hlapi
        indication, statut, _index, valeurs = await hlapi.get_cmd(
            self._engine,
            self._authentification,
            self._transport,
            hlapi.ContextData(),
            *[hlapi.ObjectType(hlapi.ObjectIdentity(oid)) for oid in oids],
        )
        if indication:
            raise _ErreurSnmp(_message_erreur(indication))
        if statut:
            return None
        absents = (hlapi.NoSuchInstance, hlapi.NoSuchObject, hlapi.EndOfMibView)
        return [
            (str(oid), valeur)
            for oid, valeur in valeurs
            if not isinstance(valeur, absents)
        ]


async def _lire_compteur_et_serie(
    session: _SessionSnmp, oid_compteur: str, oid_serie: str
) -> list[tuple[str, object]]:
    """Lit le compteur et le numéro de série d'une imprimante."""
    valeurs = await session.lire(oid_compteur, oid_serie)
    if valeurs is not None:
        return valeurs

    # En SNMPv1, une seule valeur absente fait échouer toute la demande.
    # On relit donc le compteur puis la série, chacun de son côté.
    for oid in (oid_compteur, f"{oid_compteur}.1"):
        valeurs = await session.lire(oid)
        if valeurs is not None:
            break
    else:
        return []

    for oid in (f"{oid_serie}.1", oid_serie, f"{oid_serie}.0"):
        try:
            serie = await session.lire(oid)
        except _ErreurSnmp:
            continue  # La série est facultative : le compteur suffit.
        if serie is not None:
            return valeurs + serie
    return valeurs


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
    """Lit le compteur d'une imprimante et vérifie que c'est bien la bonne."""
    async with _SessionSnmp(
        adresse_ip=adresse_ip,
        port=port,
        community=community,
        version=version,
        timeout=timeout,
        retries=retries,
    ) as session:

        def echec(message: str, **details) -> ResultatLecture:
            return ResultatLecture(
                statut=LectureSNMP.Statut.ECHEC,
                message=message,
                duree_ms=session.duree_ms(),
                **details,
            )

        try:
            valeurs = await _lire_compteur_et_serie(session, oid_compteur, oid_serie)
        except _ErreurSnmp as exc:
            return echec(str(exc))

        compteur: int | None = None
        numero_serie_lu = ""
        for oid, valeur in valeurs:
            if oid.startswith(oid_compteur):
                try:
                    compteur = int(valeur)
                except (TypeError, ValueError):
                    return echec("La valeur du compteur SNMP n'est pas un entier.")
            elif oid.startswith(oid_serie):
                numero_serie_lu = _valeur_texte(valeur)

        if compteur is None:
            return echec(
                f"L'imprimante n'expose pas le compteur attendu ({oid_compteur}).",
                numero_serie_lu=numero_serie_lu,
            )

        attendu = _normaliser_serie(numero_serie_attendu or "")
        lu = _normaliser_serie(numero_serie_lu)
        if attendu and lu and attendu != lu:
            return echec(
                "IP incohérente : numéro de série incohérent — l'imprimante "
                f"interrogée déclare la série « {numero_serie_lu} », alors "
                f"que la fiche attend « {numero_serie_attendu} ».",
                numero_serie_lu=numero_serie_lu,
                code_erreur=CODE_ERREUR_SERIE_INCOHERENTE,
                numero_serie_attendu=numero_serie_attendu or "",
            )

        return ResultatLecture(
            statut=LectureSNMP.Statut.SUCCES,
            message="",
            duree_ms=session.duree_ms(),
            compteur=compteur,
            numero_serie_lu=numero_serie_lu,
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
    """Vérifie qu'un équipement répond, via son nom et sa description."""
    async with _SessionSnmp(
        adresse_ip=adresse_ip,
        port=port,
        community=community,
        version=version,
        timeout=timeout,
        retries=retries,
    ) as session:

        def echec(message: str) -> ResultatTestSNMP:
            return ResultatTestSNMP(
                statut=LectureSNMP.Statut.ECHEC,
                message=message,
                duree_ms=session.duree_ms(),
            )

        try:
            valeurs = await session.lire(OID_SYS_DESCR, OID_SYS_NAME)
            if valeurs is None:
                valeurs = await session.lire(OID_SYS_DESCR)
        except _ErreurSnmp as exc:
            return echec(str(exc))
        if valeurs is None:
            return echec(
                "L'équipement ne répond pas aux requêtes SNMP standard (MIB-II)."
            )

        textes = {oid: _valeur_texte(valeur) for oid, valeur in valeurs}
        sys_descr = textes.get(OID_SYS_DESCR, "")
        sys_name = textes.get(OID_SYS_NAME, "")
        if not sys_descr and not sys_name:
            return echec(
                "L'équipement n'a renvoyé aucune information SNMP exploitable."
            )

        return ResultatTestSNMP(
            statut=LectureSNMP.Statut.SUCCES,
            message="Connexion SNMP établie : l'équipement répond sur le réseau.",
            duree_ms=session.duree_ms(),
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


def _interroger(investissement: Investissement) -> ResultatLecture:
    """Interroge une imprimante sans toucher à la base de données.

    Cette fonction peut donc tourner dans plusieurs threads à la fois.
    """

    def echec(message: str) -> ResultatLecture:
        return ResultatLecture(
            statut=LectureSNMP.Statut.ECHEC, message=message, duree_ms=0
        )

    if not investissement.snmp_actif:
        return echec("La supervision SNMP n'est pas activée pour cet équipement.")

    if not investissement.adresse_ip:
        return echec("Aucune adresse IP n'est renseignée pour cet équipement.")

    if investissement.snmp_version not in ("v1", "v2c"):
        return echec(
            "Seules les versions SNMP v1 et v2c sont prises en charge "
            "pour le moment."
        )

    timeout, retries, default_community = _parametres_snmp_defaut()
    community = investissement.snmp_community or default_community
    oid_compteur = (
        investissement.snmp_oid_compteur or OID_COMPTEUR_STANDARD
    )

    return _executer_snmp(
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
        ResultatLecture,
    )


def lire_compteur(
    *,
    investissement: Investissement,
    source: str = LectureSNMP.Source.MANUEL,
) -> LectureSNMP:
    """Interroge une imprimante et enregistre la lecture (succès ou échec)."""
    return _enregistrer(
        investissement=investissement,
        resultat=_interroger(investissement),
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
            ResultatLecture,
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


def equipements_supervises() -> QuerySet[Investissement]:
    """Équipements que l'on peut lire : SNMP activé et adresse IP renseignée."""
    return Investissement.objects.filter(
        snmp_actif=True, adresse_ip__isnull=False
    ).order_by("code_inventaire")


def lire_compteurs(
    equipements: Iterable[Investissement],
) -> Iterator[LectureSNMP]:
    """Lit plusieurs équipements à la fois et enregistre chaque lecture.

    Les threads ne font qu'attendre les réponses du réseau. Tous les
    enregistrements se font ici, l'un après l'autre et dans l'ordre reçu.
    """
    equipements = list(equipements)
    with ThreadPoolExecutor(
        max_workers=settings.SNMP_LECTURES_SIMULTANEES
    ) as executor:
        resultats = executor.map(_interroger, equipements)
        for equipement, resultat in zip(equipements, resultats, strict=True):
            yield _enregistrer(
                investissement=equipement,
                resultat=resultat,
                source=LectureSNMP.Source.PLANIFIE,
            )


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
