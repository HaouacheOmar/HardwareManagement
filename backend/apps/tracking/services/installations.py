"""Pose et retrait des consommables, installation réseau des équipements."""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.catalog.models import Consommable, Investissement, TypeConsommable
from apps.catalog.services import invalidate_types_consommable_cache
from apps.core.exceptions import BusinessLogicError, TransitionStatutInvalideError
from apps.organization.models import Employe

from .. import snmp
from ..models import InstallationConsommable, RetourConsommable
from ._commun import (
    _assert_it_operator,
    _assert_operateur_peut_agir,
    _attribution_active,
    _change_consommable_statut,
    _relever_compteur,
)

# Un seul à la fois par référence. Une imprimante couleur reste possible : chaque
# couleur a sa propre référence, donc son propre type de consommable.
CATEGORIES_UN_SEUL_ACTIF = (
    TypeConsommable.Categorie.TONER,
    TypeConsommable.Categorie.CARTOUCHE,
)


def _refuser_doublon_actif(
    investissement: Investissement, type_consommable: TypeConsommable
) -> None:
    """Refuse un 2e toner ou une 2e cartouche du même type sur l'équipement.

    Une pièce dont le retour est déclaré ne bloque pas : elle a quitté la
    machine, même si le service IT n'a pas encore fait le diagnostic.
    """
    if type_consommable.categorie not in CATEGORIES_UN_SEUL_ACTIF:
        return
    en_place = (
        InstallationConsommable.objects.filter(
            investissement=investissement,
            consommable__type_consommable=type_consommable,
            date_retrait__isnull=True,
        )
        .exclude(
            consommable__in=RetourConsommable.objects.filter(
                consommable__isnull=False, verdict_diagnostic__isnull=True
            ).values("consommable")
        )
        .select_related("consommable")
        .first()
    )
    if en_place is None:
        return
    piece = en_place.consommable.code_barre_lot or f"pièce #{en_place.consommable_id}"
    raise BusinessLogicError(
        f"« {type_consommable.designation} » est déjà installé sur cet équipement "
        f"({piece}). Retirez-le ou déclarez son retour d'abord.",
        code="consommable_deja_installe",
    )


@transaction.atomic
def installer_consommable(
    *,
    operateur_it: Employe,
    consommable: Consommable,
    investissement: Investissement,
    compteur_inv_debut: int,
) -> InstallationConsommable:
    """Monte un consommable doté sur un équipement affecté (UC-06).

    Vérifie la compatibilité catalogue, l'appartenance du consommable et de
    l'équipement au même département, puis bascule la pièce au statut
    ``INSTALLE``. L'opérateur est un membre du service IT ou un employé du
    département détenteur.
    """
    if compteur_inv_debut is None or compteur_inv_debut < 0:
        raise BusinessLogicError(
            "Le compteur de début doit être positif ou nul.",
            code="compteur_invalide",
        )

    # Ordre de verrouillage homogène avec le catalogue : type puis pièce.
    TypeConsommable.objects.select_for_update().get(
        pk=consommable.type_consommable_id
    )
    locked_consommable = (
        Consommable.objects.select_for_update()
        .select_related("type_consommable")
        .get(pk=consommable.pk)
    )
    locked_investissement = (
        Investissement.objects.select_for_update()
        .select_related("type_investissement")
        .get(pk=investissement.pk)
    )

    if locked_consommable.statut != Consommable.Statut.DOTE:
        raise TransitionStatutInvalideError(
            f"Le consommable {locked_consommable} doit être au statut DOTE "
            f"pour être installé (statut actuel : {locked_consommable.statut})."
        )

    if locked_investissement.statut != Investissement.Statut.AFFECTE:
        raise TransitionStatutInvalideError(
            f"L'équipement {locked_investissement.code_inventaire} doit être "
            "affecté à un département pour recevoir un consommable."
        )

    if locked_consommable.retours.filter(verdict_diagnostic__isnull=True).exists():
        raise BusinessLogicError(
            "Un retour est en attente de diagnostic pour ce consommable : "
            "il ne peut pas être installé.",
            code="retour_en_attente",
        )

    attribution = _attribution_active(locked_consommable)
    if attribution is None:
        raise BusinessLogicError(
            "Le consommable n'est rattaché à aucune dotation.",
            code="consommable_non_dote",
        )

    if (
        attribution.dotation.dept_destinataire_id
        != locked_investissement.departement_actuel_id
    ):
        raise BusinessLogicError(
            "Le consommable et l'équipement doivent appartenir au même département.",
            code="departement_incompatible",
        )

    _assert_operateur_peut_agir(
        operateur_it,
        departement_id=locked_investissement.departement_actuel_id,
    )

    compatible = locked_investissement.type_investissement.compatibilites.filter(
        type_consommable_id=locked_consommable.type_consommable_id
    ).exists()
    if not compatible:
        raise BusinessLogicError(
            f"Le consommable {locked_consommable.type_consommable.designation} "
            f"n'est pas compatible avec l'équipement "
            f"{locked_investissement.type_investissement.designation}.",
            code="consommable_incompatible",
        )

    # Le verrou posé sur l'équipement évite deux poses au même moment.
    _refuser_doublon_actif(locked_investissement, locked_consommable.type_consommable)

    if (
        locked_investissement.compteur_actuel is not None
        and compteur_inv_debut < locked_investissement.compteur_actuel
    ):
        raise BusinessLogicError(
            f"Le compteur de début ({compteur_inv_debut}) ne peut pas être "
            f"inférieur au compteur actuel de l'équipement "
            f"({locked_investissement.compteur_actuel}) (RG-03).",
            code="compteur_incoherent",
        )

    installation = InstallationConsommable.objects.create(
        consommable=locked_consommable,
        investissement=locked_investissement,
        compteur_inv_debut=compteur_inv_debut,
    )
    _change_consommable_statut(
        consommable=locked_consommable,
        new_statut=Consommable.Statut.INSTALLE,
    )

    transaction.on_commit(invalidate_types_consommable_cache)
    return installation


@transaction.atomic
def retirer_consommable(
    *,
    operateur_it: Employe,
    installation: InstallationConsommable,
    compteur_inv_fin: int,
    date_retrait=None,
) -> InstallationConsommable:
    """Clôture une installation et marque le consommable comme consommé."""
    _assert_it_operator(operateur_it)

    reference = (
        InstallationConsommable.objects.filter(pk=installation.pk)
        .values("consommable_id", "consommable__type_consommable_id")
        .first()
    )
    if reference is None:
        raise InstallationConsommable.DoesNotExist(
            "InstallationConsommable matching query does not exist."
        )

    # Ordre de verrouillage homogène : type, pièce, puis installation.
    TypeConsommable.objects.select_for_update().get(
        pk=reference["consommable__type_consommable_id"]
    )
    locked_consommable = (
        Consommable.objects.select_for_update()
        .select_related("type_consommable")
        .get(pk=reference["consommable_id"])
    )
    locked = (
        InstallationConsommable.objects.select_for_update()
        .select_related("investissement__type_investissement")
        .get(pk=installation.pk)
    )
    locked.consommable = locked_consommable

    if locked.date_retrait is not None:
        raise BusinessLogicError(
            "Cette installation est déjà clôturée.",
            code="installation_deja_cloturee",
        )

    if compteur_inv_fin is None or compteur_inv_fin < locked.compteur_inv_debut:
        raise BusinessLogicError(
            f"Le compteur de fin ({compteur_inv_fin}) doit être supérieur ou "
            f"égal au compteur de début ({locked.compteur_inv_debut}) (RG-03).",
            code="compteur_incoherent",
        )

    if locked_consommable.statut != Consommable.Statut.INSTALLE:
        raise TransitionStatutInvalideError(
            f"Le consommable {locked_consommable} n'est pas installé "
            f"(statut actuel : {locked_consommable.statut})."
        )

    locked.date_retrait = date_retrait or timezone.now()
    locked.compteur_inv_fin = compteur_inv_fin
    locked.full_clean()
    locked.save(update_fields=["date_retrait", "compteur_inv_fin"])
    _relever_compteur(
        investissement_id=locked.investissement_id, compteur=compteur_inv_fin
    )

    _change_consommable_statut(
        consommable=locked_consommable,
        new_statut=Consommable.Statut.CONSOMME,
    )

    transaction.on_commit(invalidate_types_consommable_cache)
    return locked


@transaction.atomic
def installer_equipement(
    *,
    operateur_it: Employe,
    investissement: Investissement,
    adresse_ip: str | None,
    snmp_actif: bool = True,
    snmp_port: int | None = None,
    snmp_version: str | None = None,
    snmp_community: str = "",
    snmp_oid_compteur: str | None = None,
) -> Investissement:
    """Configure l'installation réseau et SNMP d'un équipement (service IT).

    L'adresse IP est unique dans le parc et
    obligatoire dès que la supervision SNMP est activée.
    """
    _assert_it_operator(operateur_it)
    locked = (
        Investissement.objects.select_for_update()
        .select_related("departement_actuel", "type_investissement")
        .get(pk=investissement.pk)
    )

    if snmp_actif and not adresse_ip:
        raise BusinessLogicError(
            "L'adresse IP statique est obligatoire quand la supervision SNMP "
            "est activée.",
            code="adresse_ip_obligatoire",
        )

    if adresse_ip:
        doublon = (
            Investissement.objects.filter(adresse_ip=adresse_ip)
            .exclude(pk=locked.pk)
            .exists()
        )
        if doublon:
            raise BusinessLogicError(
                "Cette adresse IP est déjà attribuée à un autre équipement.",
                code="adresse_ip_doublon",
            )

    locked.adresse_ip = adresse_ip or None
    locked.snmp_actif = snmp_actif
    if snmp_port is not None:
        locked.snmp_port = snmp_port
    if snmp_version is not None:
        locked.snmp_version = snmp_version
    if snmp_oid_compteur is not None:
        locked.snmp_oid_compteur = snmp_oid_compteur.strip()
    if snmp_community.strip():
        locked.snmp_community = snmp_community.strip()

    try:
        locked.save(
            update_fields=[
                "adresse_ip",
                "snmp_actif",
                "snmp_port",
                "snmp_version",
                "snmp_community",
                "snmp_oid_compteur",
            ]
        )
    except IntegrityError as exc:  # pragma: no cover - course entre requêtes
        raise BusinessLogicError(
            "Cette adresse IP est déjà attribuée à un autre équipement.",
            code="adresse_ip_doublon",
        ) from exc
    return locked


# Distingue « adresse IP non fournie » de « adresse IP vidée » (None).
_OMIS = object()


def tester_connexion_snmp(
    *,
    operateur: Employe,
    investissement: Investissement,
    adresse_ip: str | None | object = _OMIS,
    snmp_port: int | None = None,
    snmp_version: str | None = None,
    snmp_community: str = "",
    snmp_oid_compteur: str | None = None,
):
    """Teste la communication SNMP avec un équipement (service IT).

    Les paramètres viennent du formulaire ou, à défaut, de la fiche.
    """
    _assert_it_operator(operateur)
    locked = Investissement.objects.select_related(
        "type_investissement",
    ).get(pk=investissement.pk)

    if adresse_ip is _OMIS:
        ip_effective = str(locked.adresse_ip) if locked.adresse_ip else None
    else:
        ip_effective = adresse_ip

    return snmp.tester_connexion(
        investissement=locked,
        adresse_ip=ip_effective,
        port=snmp_port,
        version=snmp_version,
        community=snmp_community,
        oid_compteur=snmp_oid_compteur,
    )
