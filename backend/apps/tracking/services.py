"""Services métier du suivi d'exploitation et de l'audit des retours.

Chaque écriture est atomique et verrouille les objets physiques concernés
(`select_for_update`) avant toute transition de statut dans le catalogue.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.catalog.models import Consommable, Investissement, TypeConsommable
from apps.catalog.services import (
    adjust_type_consommable_stock,
    change_consommable_statut,
    invalidate_departement_assets_cache,
    invalidate_types_consommable_cache,
    update_investissement_compteur,
)
from apps.core.cache import CacheKeys, invalidate, invalidate_prefix
from apps.core.exceptions import (
    BusinessLogicError,
    ServiceITRequisError,
    TransitionStatutInvalideError,
)
from apps.organization.models import Employe, Role

from .models import (
    InstallationConsommable,
    LectureSNMP,
    ReleveCompteur,
    RetourConsommable,
)

# Seuil d'usure considéré comme normal par rapport au rendement théorique.
SEUIL_USURE_NORMALE = 0.9
# Écart minimal entre usage vérifié et usage déclaré pour qualifier une anomalie.
RATIO_ANOMALIE_DEPT = 1.5



def _assert_it_operator(operateur_it: Employe) -> None:
    """Vérifie que l'opérateur est un compte actif du service informatique."""
    departement = getattr(operateur_it, "departement", None)
    if not getattr(operateur_it, "est_actif", False) or not (
        departement and departement.est_service_it
    ):
        raise ServiceITRequisError(
            "L'opérateur doit être un compte actif du service informatique."
        )


def _assert_operateur_peut_agir(
    operateur: Employe, *, departement_id: int | None
) -> None:
    """Autorise le gestionnaire de stock IT, ou un employé sur son département.

    Le service informatique conserve l'exclusivité des opérations de stock ;
    un employé ne peut agir que sur les actifs de son propre département.
    """
    if not getattr(operateur, "est_actif", False):
        raise ServiceITRequisError(
            "L'opérateur doit être un compte employé actif."
        )

    departement = getattr(operateur, "departement", None)
    if departement and departement.est_service_it:
        if operateur.role not in (Role.ADMIN_IT, Role.GESTIONNAIRE_STOCK):
            raise ServiceITRequisError(
                "Cette action est réservée à l'administrateur ou au gestionnaire "
                "de stock du service informatique."
            )
        return

    if departement_id is None or operateur.departement_id != departement_id:
        raise BusinessLogicError(
            "Vous ne pouvez agir que sur les équipements et consommables de "
            "votre département.",
            code="departement_incompatible",
        )


def _assert_declarant(declarant: Employe) -> None:
    if not getattr(declarant, "est_actif", False) or not getattr(
        declarant, "departement_id", None
    ):
        raise BusinessLogicError(
            "Le déclarant doit être un compte employé actif rattaché à un département.",
            code="declarant_invalide",
        )


def _catalog_error(exc: DjangoValidationError) -> BusinessLogicError:
    message = exc.messages[0] if exc.messages else str(exc)
    return BusinessLogicError(message, code="catalogue_invalide")


def _invalidate_tracking_caches(
    *, departement_ids: Iterable[int | None] = ()
) -> None:
    """Invalide les caches dépendants après commit (IMPLEMENTATION §5.6)."""
    invalidate_types_consommable_cache()
    for departement_id in {dept_id for dept_id in departement_ids if dept_id}:
        invalidate_departement_assets_cache(departement_id=departement_id)
    invalidate(CacheKeys.DASHBOARD_IT_SUMMARY)
    invalidate_prefix("tracking:")


def _get_attribution(consommable: Consommable):
    """Retourne l'attribution de dotation du consommable, ou ``None``."""
    return getattr(consommable, "attribution", None)


def _change_consommable_statut(
    *, consommable: Consommable, new_statut: str
) -> Consommable:
    try:
        return change_consommable_statut(
            consommable=consommable,
            new_statut=new_statut,
        )
    except DjangoValidationError as exc:
        raise _catalog_error(exc) from exc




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
    ``INSTALLE``. L'opérateur est le gestionnaire de stock IT ou un employé du
    département détenteur.
    """
    if compteur_inv_debut is None or compteur_inv_debut < 0:
        raise BusinessLogicError(
            "Le compteur de début doit être positif ou nul.",
            code="compteur_invalide",
        )

    locked_consommable = (
        Consommable.objects.select_for_update()
        .select_related("type_consommable")
        .get(pk=consommable.pk)
    )
    locked_investissement = (
        Investissement.objects.select_for_update()
        .select_related("type_investissement", "departement_actuel")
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

    attribution = _get_attribution(locked_consommable)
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

    departement_id = locked_investissement.departement_actuel_id
    transaction.on_commit(
        lambda: _invalidate_tracking_caches(departement_ids=(departement_id,))
    )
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

    locked = (
        InstallationConsommable.objects.select_for_update()
        .select_related("consommable", "investissement")
        .get(pk=installation.pk)
    )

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

    locked_consommable = Consommable.objects.select_for_update().get(
        pk=locked.consommable_id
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

    _change_consommable_statut(
        consommable=locked_consommable,
        new_statut=Consommable.Statut.CONSOMME,
    )

    departement_id = locked.investissement.departement_actuel_id
    transaction.on_commit(
        lambda: _invalidate_tracking_caches(departement_ids=(departement_id,))
    )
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
    """Configure l'installation réseau et SNMP d'un équipement.

    L'opérateur est le gestionnaire de stock IT ou un employé du département
    auquel l'équipement est affecté. L'adresse IP est unique dans le parc et
    obligatoire dès que la supervision SNMP est activée.
    """
    locked = (
        Investissement.objects.select_for_update()
        .select_related("departement_actuel")
        .get(pk=investissement.pk)
    )
    _assert_operateur_peut_agir(
        operateur_it, departement_id=locked.departement_actuel_id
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

    departement_id = locked.departement_actuel_id
    transaction.on_commit(
        lambda: (
            invalidate_departement_assets_cache(departement_id=departement_id),
            invalidate(CacheKeys.DASHBOARD_IT_SUMMARY),
        )
    )
    return locked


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
    """Teste la communication SNMP avec un équipement (paramètres du formulaire ou enregistrés)."""
    locked = Investissement.objects.select_related(
        "departement_actuel",
        "type_investissement",
    ).get(pk=investissement.pk)
    _assert_operateur_peut_agir(
        operateur, departement_id=locked.departement_actuel_id
    )

    if adresse_ip is _OMIS:
        ip_effective = str(locked.adresse_ip) if locked.adresse_ip else None
    else:
        ip_effective = adresse_ip

    from . import snmp

    return snmp.tester_connexion(
        investissement=locked,
        adresse_ip=ip_effective,
        port=snmp_port,
        version=snmp_version,
        community=snmp_community,
        oid_compteur=snmp_oid_compteur,
    )


@transaction.atomic
def enregistrer_releve_compteur(
    *,
    operateur_it: Employe,
    investissement: Investissement,
    date_debut_periode,
    date_fin_periode,
    compteur_debut: int,
    compteur_fin: int,
    lecture_snmp: LectureSNMP | None = None,
) -> ReleveCompteur:
    """Enregistre un relevé périodique et met à jour le compteur de l'équipement.

    L'opérateur est le gestionnaire de stock IT ou un employé du département
    auquel l'équipement est affecté.
    """
    if date_debut_periode is None or date_fin_periode is None:
        raise BusinessLogicError(
            "Les dates de début et de fin de période sont obligatoires.",
            code="periode_invalide",
        )
    if date_fin_periode < date_debut_periode:
        raise BusinessLogicError(
            "La date de fin de période doit être postérieure ou égale à la "
            "date de début.",
            code="periode_invalide",
        )
    if compteur_debut is None or compteur_fin is None or compteur_debut < 0:
        raise BusinessLogicError(
            "Les compteurs doivent être positifs ou nuls.",
            code="compteur_invalide",
        )
    if compteur_fin < compteur_debut:
        raise BusinessLogicError(
            "Le compteur de fin doit être supérieur ou égal au compteur de début.",
            code="compteur_incoherent",
        )

    locked = Investissement.objects.select_for_update().get(pk=investissement.pk)

    _assert_operateur_peut_agir(
        operateur_it, departement_id=locked.departement_actuel_id
    )

    if (
        locked.compteur_actuel is not None
        and compteur_debut < locked.compteur_actuel
    ):
        raise BusinessLogicError(
            f"Le compteur de début ({compteur_debut}) ne peut pas être "
            f"inférieur au dernier compteur validé ({locked.compteur_actuel}) "
            "(RG-03).",
            code="compteur_incoherent",
        )

    dernier = (
        ReleveCompteur.objects.filter(investissement=locked)
        .order_by("-date_fin_periode", "-id")
        .first()
    )
    if dernier is not None and compteur_debut < dernier.compteur_fin:
        raise BusinessLogicError(
            f"Le compteur de début ({compteur_debut}) ne peut pas être "
            f"inférieur au dernier relevé ({dernier.compteur_fin}) (RG-03).",
            code="compteur_incoherent",
        )

    source = ReleveCompteur.Source.MANUEL
    if lecture_snmp is not None:
        lecture = LectureSNMP.objects.get(pk=lecture_snmp.pk)
        if lecture.investissement_id != locked.pk:
            raise BusinessLogicError(
                "La lecture SNMP ne concerne pas cet équipement.",
                code="lecture_snmp_incoherente",
            )
        if (
            lecture.statut != LectureSNMP.Statut.SUCCES
            or lecture.compteur is None
        ):
            raise BusinessLogicError(
                "La lecture SNMP sélectionnée n'a pas abouti.",
                code="lecture_snmp_invalide",
            )
        if lecture.compteur != compteur_fin:
            raise BusinessLogicError(
                f"Le compteur de fin ({compteur_fin}) ne correspond pas à la "
                f"lecture SNMP ({lecture.compteur}).",
                code="compteur_incoherent",
            )
        source = ReleveCompteur.Source.SNMP

    releve = ReleveCompteur.objects.create(
        investissement=locked,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        compteur_debut=compteur_debut,
        compteur_fin=compteur_fin,
        source=source,
        lecture_snmp=lecture_snmp,
    )

    try:
        update_investissement_compteur(
            investissement_id=locked.pk,
            nouveau_compteur=compteur_fin,
        )
    except DjangoValidationError as exc:
        raise _catalog_error(exc) from exc

    departement_id = locked.departement_actuel_id
    transaction.on_commit(
        lambda: _invalidate_tracking_caches(departement_ids=(departement_id,))
    )
    return releve


def lire_compteur_snmp(
    *, operateur: Employe, investissement: Investissement
) -> LectureSNMP:
    """Interroge le compteur d'un équipement par SNMP.

    La lecture est toujours journalisée, y compris en cas d'échec. Les droits
    sont ceux du relevé : gestionnaire de stock IT ou employé du département
    détenteur.
    """
    locked = Investissement.objects.select_related("departement_actuel").get(
        pk=investissement.pk
    )
    _assert_operateur_peut_agir(
        operateur, departement_id=locked.departement_actuel_id
    )

    from . import snmp

    return snmp.lire_compteur(investissement=locked)


def derniere_lecture_snmp(
    *, operateur: Employe, investissement: Investissement
) -> LectureSNMP | None:
    """Dernière lecture SNMP réussie, si l'opérateur peut voir l'équipement."""
    locked = Investissement.objects.select_related("departement_actuel").get(
        pk=investissement.pk
    )
    _assert_operateur_peut_agir(
        operateur, departement_id=locked.departement_actuel_id
    )

    from . import snmp

    return snmp.derniere_lecture_reussie(investissement=locked)




@transaction.atomic
def declarer_retour_consommable(
    *,
    declarant: Employe,
    type_consommable: TypeConsommable,
    quantite_retournee: int,
    motif_retour: str,
    consommable: Consommable | None = None,
    usage_declare_dept: int | None = None,
) -> RetourConsommable:
    """Déclare la restitution d'un consommable par un département (UC-07)."""
    _assert_declarant(declarant)

    if not motif_retour or not motif_retour.strip():
        raise BusinessLogicError(
            "Le motif du retour est obligatoire.",
            code="motif_retour_obligatoire",
        )
    if quantite_retournee is None or quantite_retournee <= 0:
        raise BusinessLogicError(
            "La quantité retournée doit être strictement positive.",
            code="quantite_invalide",
        )
    if usage_declare_dept is not None and usage_declare_dept < 0:
        raise BusinessLogicError(
            "L'usage déclaré doit être positif ou nul.",
            code="usage_invalide",
        )

    if type_consommable.est_tracable_unitairement:
        if consommable is None:
            raise BusinessLogicError(
                "Une pièce physique précise doit être fournie pour un "
                "consommable traçable unitairement.",
                code="consommable_requis",
            )
        if quantite_retournee != 1:
            raise BusinessLogicError(
                "La quantité retournée d'un consommable traçable est toujours 1.",
                code="quantite_invalide",
            )

        locked_consommable = (
            Consommable.objects.select_for_update()
            .select_related("type_consommable")
            .get(pk=consommable.pk)
        )
        if locked_consommable.type_consommable_id != type_consommable.pk:
            raise BusinessLogicError(
                "Le consommable retourné n'appartient pas au type déclaré.",
                code="consommable_incompatible",
            )
        if locked_consommable.statut not in (
            Consommable.Statut.DOTE,
            Consommable.Statut.INSTALLE,
        ):
            raise TransitionStatutInvalideError(
                f"Le consommable {locked_consommable} ne peut pas être retourné "
                f"depuis le statut {locked_consommable.statut}."
            )

        attribution = _get_attribution(locked_consommable)
        if attribution is None or (
            attribution.dotation.dept_destinataire_id != declarant.departement_id
        ):
            raise BusinessLogicError(
                "Vous ne pouvez retourner qu'un consommable doté à votre département.",
                code="departement_incompatible",
            )

        if RetourConsommable.objects.filter(consommable=locked_consommable).exists():
            raise BusinessLogicError(
                "Un dossier de retour existe déjà pour ce consommable.",
                code="retour_deja_declare",
            )
    else:
        if consommable is not None:
            raise BusinessLogicError(
                "Un consommable non traçable unitairement ne référence pas de "
                "pièce physique.",
                code="consommable_non_tracable",
            )
        locked_consommable = None

    retour = RetourConsommable.objects.create(
        type_consommable=type_consommable,
        consommable=locked_consommable,
        departement_retour=declarant.departement,
        quantite_retournee=quantite_retournee,
        motif_retour=motif_retour.strip(),
        usage_declare_dept=usage_declare_dept,
    )
    return retour


def _verdict_automatique(
    *, retour: RetourConsommable, usage_verifie: int, statut_consommable: str | None
) -> str:
    """Détermine le verdict technique à partir des compteurs et du rendement."""
    if statut_consommable == Consommable.Statut.DOTE and usage_verifie == 0:
        return RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION

    rendement = retour.type_consommable.rendement_theorique
    usage_declare = retour.usage_declare_dept

    if (
        usage_declare is not None
        and usage_verifie >= usage_declare * RATIO_ANOMALIE_DEPT
        and (rendement is None or usage_verifie >= rendement * 0.5)
    ):
        return RetourConsommable.VerdictDiagnostic.ANOMALIE_DEPT

    if rendement and usage_verifie >= rendement * SEUIL_USURE_NORMALE:
        return RetourConsommable.VerdictDiagnostic.USURE_NORMALE

    if usage_declare is None and rendement:
        return RetourConsommable.VerdictDiagnostic.DEFAUT_CONSOMMABLE

    if usage_declare is not None and usage_verifie <= usage_declare * 1.2:
        return RetourConsommable.VerdictDiagnostic.DEFAUT_CONSOMMABLE

    return RetourConsommable.VerdictDiagnostic.USURE_NORMALE


def _cloturer_installation_active(
    *,
    consommable: Consommable,
    compteur_inv_fin: int | None,
) -> int | None:
    """Clôt l'installation active du consommable et retourne l'usage vérifié."""
    installation = (
        InstallationConsommable.objects.select_for_update()
        .select_related("investissement")
        .filter(consommable=consommable, date_retrait__isnull=True)
        .order_by("-date_installation", "-id")
        .first()
    )

    if installation is None:
        dernier = (
            InstallationConsommable.objects.filter(
                consommable=consommable,
                compteur_inv_fin__isnull=False,
            )
            .order_by("-date_installation", "-id")
            .first()
        )
        if dernier is None:
            return 0 if consommable.statut == Consommable.Statut.DOTE else None
        return dernier.compteur_inv_fin - dernier.compteur_inv_debut

    if compteur_inv_fin is None:
        equipement = installation.investissement
        if equipement.snmp_actif and equipement.adresse_ip:
            from . import snmp

            lecture = snmp.lire_compteur(investissement=equipement)
            if (
                lecture.statut == LectureSNMP.Statut.SUCCES
                and lecture.compteur is not None
                and lecture.compteur >= installation.compteur_inv_debut
            ):
                compteur_inv_fin = lecture.compteur

        if compteur_inv_fin is None:
            compteur_inv_fin = equipement.compteur_actuel

    if compteur_inv_fin is None or compteur_inv_fin < installation.compteur_inv_debut:
        raise BusinessLogicError(
            "Un compteur de fin supérieur ou égal au compteur de début est "
            "obligatoire pour clôturer l'installation (RG-03).",
            code="compteur_incoherent",
        )

    installation.date_retrait = timezone.now()
    installation.compteur_inv_fin = compteur_inv_fin
    installation.full_clean()
    installation.save(update_fields=["date_retrait", "compteur_inv_fin"])
    return compteur_inv_fin - installation.compteur_inv_debut


@transaction.atomic
def valider_diagnostic_retour(
    *,
    retour: RetourConsommable,
    employe_it: Employe,
    verdict_diagnostic: str | None = None,
    commentaire_it: str | None = None,
    compteur_inv_fin: int | None = None,
) -> RetourConsommable:
    """Clôt l'audit d'un retour, calcule l'usage réel et applique le verdict."""
    _assert_it_operator(employe_it)

    locked = (
        RetourConsommable.objects.select_for_update()
        .select_related("type_consommable", "consommable")
        .get(pk=retour.pk)
    )

    if locked.verdict_diagnostic is not None:
        raise BusinessLogicError(
            "Ce dossier de retour a déjà été diagnostiqué.",
            code="retour_deja_traite",
        )

    if verdict_diagnostic is not None and (
        verdict_diagnostic not in RetourConsommable.VerdictDiagnostic.values
    ):
        raise BusinessLogicError(
            f"Verdict de diagnostic inconnu : {verdict_diagnostic}.",
            code="verdict_invalide",
        )

    usage_verifie: int | None = None
    statut_consommable: str | None = None

    if locked.consommable is not None:
        locked_consommable = Consommable.objects.select_for_update().get(
            pk=locked.consommable_id
        )
        if locked_consommable.type_consommable_id != locked.type_consommable_id:
            raise BusinessLogicError(
                "Le consommable du retour ne correspond pas au type déclaré.",
                code="consommable_incompatible",
            )

        statut_consommable = locked_consommable.statut
        usage_verifie = _cloturer_installation_active(
            consommable=locked_consommable,
            compteur_inv_fin=compteur_inv_fin,
        )

        if verdict_diagnostic is None:
            if usage_verifie is None:
                raise BusinessLogicError(
                    "Aucun compteur exploitable : le verdict doit être fourni "
                    "explicitement.",
                    code="verdict_requis",
                )
            verdict_diagnostic = _verdict_automatique(
                retour=locked,
                usage_verifie=usage_verifie,
                statut_consommable=statut_consommable,
            )

        if verdict_diagnostic == RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION:
            if statut_consommable == Consommable.Statut.DOTE or statut_consommable == Consommable.Statut.RETOURNE:
                _change_consommable_statut(
                    consommable=locked_consommable,
                    new_statut=Consommable.Statut.EN_STOCK,
                )
            elif statut_consommable == Consommable.Statut.INSTALLE:
                _change_consommable_statut(
                    consommable=locked_consommable,
                    new_statut=Consommable.Statut.RETOURNE,
                )
        elif statut_consommable in (
            Consommable.Statut.DOTE,
            Consommable.Statut.INSTALLE,
        ):
            _change_consommable_statut(
                consommable=locked_consommable,
                new_statut=Consommable.Statut.RETOURNE,
            )
    else:
        if verdict_diagnostic is None:
            raise BusinessLogicError(
                "Le verdict doit être fourni explicitement pour un consommable "
                "non traçable unitairement.",
                code="verdict_requis",
            )
        if verdict_diagnostic == RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION:
            adjust_type_consommable_stock(
                type_consommable_id=locked.type_consommable_id,
                delta=locked.quantite_retournee,
            )

    locked.employe_it = employe_it
    locked.usage_verifie_inv = usage_verifie
    locked.verdict_diagnostic = verdict_diagnostic
    locked.commentaire_it = commentaire_it
    locked.full_clean()
    locked.save(
        update_fields=[
            "employe_it",
            "usage_verifie_inv",
            "verdict_diagnostic",
            "commentaire_it",
        ]
    )

    transaction.on_commit(
        lambda: _invalidate_tracking_caches(
            departement_ids=(locked.departement_retour_id,)
        )
    )
    return locked


def get_installation_active(
    *, consommable: Consommable
) -> InstallationConsommable | None:
    """Retourne l'installation en cours d'un consommable, s'il y en a une."""
    return InstallationConsommable.objects.filter(
        consommable=consommable,
        date_retrait__isnull=True,
    ).first()
