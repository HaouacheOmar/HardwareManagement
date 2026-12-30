"""Retours de consommables : déclaration par un département, diagnostic par l'IT."""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.catalog.models import Consommable, TypeConsommable
from apps.catalog.services import (
    adjust_type_consommable_stock,
    invalidate_types_consommable_cache,
)
from apps.core.exceptions import BusinessLogicError, TransitionStatutInvalideError
from apps.inventory.models import LigneDotation
from apps.organization.models import Departement, Employe

from .. import snmp
from ..models import InstallationConsommable, LectureSNMP, RetourConsommable
from ._commun import (
    _assert_declarant,
    _assert_it_operator,
    _assert_operateur_peut_agir,
    _attribution_active,
    _change_consommable_statut,
    _relever_compteur,
)

# À partir de 90 % du rendement théorique, l'usure est considérée normale.
SEUIL_USURE_NORMALE = 0.9
# Usage réel au moins 1,5 fois supérieur à l'usage déclaré : anomalie du département.
RATIO_ANOMALIE_DEPT = 1.5
# Nombre d'essais si l'installation change pendant la lecture SNMP.
MAX_TENTATIVES_DIAGNOSTIC = 2


class _PrelectureSnmpObsolete(Exception):
    """L'installation active a changé depuis la prélecture SNMP."""


class _DiagnosticConcurrentError(BusinessLogicError):
    """Conflit de concurrence persistant pendant le diagnostic d'un retour."""

    status_code = 409
    default_code = "diagnostic_concurrent"
    default_message = (
        "L'installation active a changé pendant le diagnostic. "
        "Veuillez réessayer."
    )


def _verrouiller_piece_retournee(
    consommable: Consommable, type_consommable: TypeConsommable, declarant: Employe
) -> tuple[Consommable, Departement]:
    """Verrouille la pièce et vérifie que le déclarant peut la retourner.

    Renvoie aussi le département qui a reçu la pièce : c'est toujours lui qui
    figure sur le retour, même si le service IT fait la déclaration.
    """
    TypeConsommable.objects.select_for_update().get(
        pk=type_consommable.pk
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

    attribution = _attribution_active(locked_consommable)
    if attribution is None:
        raise BusinessLogicError(
            "Ce consommable n'est rattaché à aucune dotation.",
            code="consommable_non_dote",
        )
    departement = attribution.dotation.dept_destinataire
    _assert_operateur_peut_agir(declarant, departement_id=departement.pk)

    if RetourConsommable.objects.filter(
        consommable=locked_consommable, verdict_diagnostic__isnull=True
    ).exists():
        raise BusinessLogicError(
            "Un dossier de retour est déjà ouvert pour ce consommable.",
            code="retour_deja_declare",
        )
    return locked_consommable, departement


def _verifier_quantite_retournable(
    type_consommable: TypeConsommable, departement: Departement, quantite: int
) -> None:
    """Un département ne peut pas rendre plus que ce qu'il a reçu."""
    # Le verrou évite que deux retours simultanés dépassent ensemble la limite.
    TypeConsommable.objects.select_for_update().get(pk=type_consommable.pk)
    recu = LigneDotation.objects.filter(
        type_consommable=type_consommable,
        dotation__dept_destinataire=departement,
    ).aggregate(total=Sum("quantite_dotee"))["total"]
    deja_rendu = RetourConsommable.objects.filter(
        type_consommable=type_consommable,
        departement_retour=departement,
    ).aggregate(total=Sum("quantite_retournee"))["total"]
    reste = max(0, (recu or 0) - (deja_rendu or 0))
    if quantite > reste:
        raise BusinessLogicError(
            f"Le département {departement.nom_departement} peut encore retourner "
            f"{reste} unité(s) de {type_consommable.designation}, pas plus.",
            code="quantite_retour_depassee",
        )


@transaction.atomic
def declarer_retour_consommable(
    *,
    declarant: Employe,
    type_consommable: TypeConsommable,
    quantite_retournee: int,
    motif_retour: str,
    consommable: Consommable | None = None,
    usage_declare_dept: int | None = None,
    departement: Departement | None = None,
) -> RetourConsommable:
    """Déclare la restitution d'un consommable par un département (UC-07).

    Le service IT peut déclarer un retour à la place d'un département. Pour un
    consommable non traçable, il doit alors préciser ``departement`` ; pour une
    pièce traçable, on le retrouve grâce à la dotation.
    """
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

        locked_consommable, departement = _verrouiller_piece_retournee(
            consommable, type_consommable, declarant
        )
    else:
        if consommable is not None:
            raise BusinessLogicError(
                "Un consommable non traçable unitairement ne référence pas de "
                "pièce physique.",
                code="consommable_non_tracable",
            )
        locked_consommable = None
        if departement is None:
            if declarant.est_du_service_it:
                raise BusinessLogicError(
                    "Précisez le département qui rend le consommable.",
                    code="departement_requis",
                )
            departement = declarant.departement
        _assert_operateur_peut_agir(declarant, departement_id=departement.pk)
        _verifier_quantite_retournable(
            type_consommable, departement, quantite_retournee
        )

    try:
        retour = RetourConsommable.objects.create(
            type_consommable=type_consommable,
            consommable=locked_consommable,
            departement_retour=departement,
            quantite_retournee=quantite_retournee,
            motif_retour=motif_retour.strip(),
            usage_declare_dept=usage_declare_dept,
        )
    except IntegrityError as exc:
        raise BusinessLogicError(
            "Un dossier de retour est déjà ouvert pour ce consommable.",
            code="retour_deja_declare",
        ) from exc
    return retour


def _verdict_automatique(
    *,
    retour: RetourConsommable,
    usage_verifie: int | None,
    statut_consommable: str,
) -> str | None:
    """Calcule le verdict, ou renvoie ``None`` si le service IT doit choisir.

    On ne devine jamais : une pièce jamais installée peut être une erreur de
    dotation comme une pièce défectueuse, et seul le service IT peut le voir.
    """
    if usage_verifie is None or statut_consommable == Consommable.Statut.DOTE:
        return None

    Verdict = RetourConsommable.VerdictDiagnostic
    rendement = retour.type_consommable.rendement_theorique
    usage_declare = retour.usage_declare_dept

    if (
        usage_declare is not None
        and usage_verifie >= usage_declare * RATIO_ANOMALIE_DEPT
        and (rendement is None or usage_verifie >= rendement * 0.5)
    ):
        return Verdict.ANOMALIE_DEPT
    if rendement and usage_verifie >= rendement * SEUIL_USURE_NORMALE:
        return Verdict.USURE_NORMALE
    if usage_declare is None:
        return Verdict.DEFAUT_CONSOMMABLE if rendement else None
    if usage_verifie <= usage_declare * 1.2:
        return Verdict.DEFAUT_CONSOMMABLE
    return None


def _statut_apres_verdict(statut: str, verdict: str) -> str | None:
    """Donne le nouveau statut de la pièce, ou ``None`` s'il ne change pas.

    Une pièce donnée par erreur et jamais installée retourne en stock. Dans les
    autres cas, une pièce encore chez le département passe à « retournée ».
    """
    erreur_dotation = verdict == RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION
    if erreur_dotation and statut in (
        Consommable.Statut.DOTE,
        Consommable.Statut.RETOURNE,
    ):
        return Consommable.Statut.EN_STOCK
    if statut in (Consommable.Statut.DOTE, Consommable.Statut.INSTALLE):
        return Consommable.Statut.RETOURNE
    return None


def _prelire_compteur_snmp_diagnostic(
    *,
    retour_id: int,
    verdict_diagnostic: str | None,
    compteur_inv_fin: int | None,
) -> tuple[int, int | None] | None:
    """Effectue hors transaction la lecture SNMP éventuelle du diagnostic.

    Retourne ``(installation_id, compteur_lu)`` si une lecture a été tentée,
    sinon ``None``. Les validations métier restent faites sous verrous dans
    la transaction courte.
    """
    if compteur_inv_fin is not None:
        return None
    if verdict_diagnostic is not None and (
        verdict_diagnostic not in RetourConsommable.VerdictDiagnostic.values
    ):
        return None

    etat = (
        RetourConsommable.objects.filter(pk=retour_id)
        .values(
            "verdict_diagnostic",
            "consommable_id",
            "type_consommable_id",
            "consommable__type_consommable_id",
        )
        .first()
    )
    if etat is None or etat["verdict_diagnostic"] is not None:
        return None
    if etat["consommable_id"] is None:
        return None
    if (
        etat["consommable__type_consommable_id"]
        != etat["type_consommable_id"]
    ):
        return None

    installation = (
        InstallationConsommable.objects.filter(
            consommable_id=etat["consommable_id"],
            date_retrait__isnull=True,
        )
        .select_related("investissement")
        .order_by("-date_installation", "-id")
        .first()
    )
    if installation is None:
        return None
    equipement = installation.investissement
    if not (equipement.snmp_actif and equipement.adresse_ip):
        return None

    lecture = snmp.lire_compteur(investissement=equipement)
    compteur_lu = None
    if (
        lecture.statut == LectureSNMP.Statut.SUCCES
        and lecture.compteur is not None
        and lecture.compteur
        >= max(installation.compteur_inv_debut, equipement.compteur_actuel or 0)
    ):
        compteur_lu = lecture.compteur
    return installation.pk, compteur_lu


def _cloturer_installation_active(
    *,
    consommable: Consommable,
    compteur_inv_fin: int | None,
    prelecture_snmp: tuple[int, int | None] | None = None,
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
        if consommable.statut == Consommable.Statut.DOTE:
            # Jamais montée depuis sa dernière dotation. Une installation plus
            # ancienne appartient à un autre dossier.
            return 0
        dernier = (
            InstallationConsommable.objects.filter(
                consommable=consommable,
                compteur_inv_fin__isnull=False,
            )
            .order_by("-date_installation", "-id")
            .first()
        )
        if dernier is None:
            return None
        return dernier.compteur_inv_fin - dernier.compteur_inv_debut

    if compteur_inv_fin is None:
        equipement = installation.investissement
        if prelecture_snmp is not None and prelecture_snmp[0] == installation.pk:
            if prelecture_snmp[1] is not None:
                compteur_inv_fin = prelecture_snmp[1]
        elif equipement.snmp_actif and equipement.adresse_ip:
            raise _PrelectureSnmpObsolete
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
    _relever_compteur(
        investissement_id=installation.investissement_id, compteur=compteur_inv_fin
    )
    return compteur_inv_fin - installation.compteur_inv_debut


@transaction.atomic
def _valider_diagnostic_retour_en_transaction(
    *,
    retour: RetourConsommable,
    employe_it: Employe,
    verdict_diagnostic: str | None,
    commentaire_it: str | None,
    compteur_inv_fin: int | None,
    prelecture_snmp: tuple[int, int | None] | None,
) -> RetourConsommable:
    locked = (
        RetourConsommable.objects.select_for_update()
        .select_related(
            "type_consommable",
            "consommable__type_consommable",
            "departement_retour",
            "employe_it",
        )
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
    locked_consommable: Consommable | None = None

    if locked.consommable is not None:
        # Ordre de verrouillage homogène : type puis pièce.
        TypeConsommable.objects.select_for_update().get(
            pk=locked.consommable.type_consommable_id
        )
        locked_consommable = (
            Consommable.objects.select_for_update()
            .select_related("type_consommable")
            .get(pk=locked.consommable_id)
        )
        if locked_consommable.type_consommable_id != locked.type_consommable_id:
            raise BusinessLogicError(
                "Le consommable du retour ne correspond pas au type déclaré.",
                code="consommable_incompatible",
            )

        usage_verifie = _cloturer_installation_active(
            consommable=locked_consommable,
            compteur_inv_fin=compteur_inv_fin,
            prelecture_snmp=prelecture_snmp,
        )
        if verdict_diagnostic is None:
            verdict_diagnostic = _verdict_automatique(
                retour=locked,
                usage_verifie=usage_verifie,
                statut_consommable=locked_consommable.statut,
            )

    if verdict_diagnostic is None:
        raise BusinessLogicError(
            "Le verdict ne peut pas être calculé pour ce retour : choisissez-le.",
            code="verdict_requis",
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

    # Le dossier est fermé avant de libérer la pièce : tant qu'un retour est
    # ouvert, elle ne peut pas revenir en stock.
    if locked_consommable is not None:
        nouveau_statut = _statut_apres_verdict(
            locked_consommable.statut, verdict_diagnostic
        )
        if nouveau_statut is not None:
            _change_consommable_statut(
                consommable=locked_consommable, new_statut=nouveau_statut
            )
    elif verdict_diagnostic == RetourConsommable.VerdictDiagnostic.ERREUR_DOTATION:
        adjust_type_consommable_stock(
            type_consommable_id=locked.type_consommable_id,
            delta=locked.quantite_retournee,
        )

    transaction.on_commit(invalidate_types_consommable_cache)
    return locked


def valider_diagnostic_retour(
    *,
    retour: RetourConsommable,
    employe_it: Employe,
    verdict_diagnostic: str | None = None,
    commentaire_it: str | None = None,
    compteur_inv_fin: int | None = None,
) -> RetourConsommable:
    """Clôt l'audit d'un retour, calcule l'usage réel et applique le verdict.

    La lecture SNMP éventuelle est effectuée hors transaction pour ne pas
    conserver de verrous SQL Server pendant les délais réseau. Si
    l'installation active change entre la prélecture et la transaction courte,
    la transaction est annulée et une nouvelle prélecture est tentée dans une
    limite bornée.
    """
    _assert_it_operator(employe_it)
    for _tentative in range(MAX_TENTATIVES_DIAGNOSTIC):
        prelecture_snmp = _prelire_compteur_snmp_diagnostic(
            retour_id=retour.pk,
            verdict_diagnostic=verdict_diagnostic,
            compteur_inv_fin=compteur_inv_fin,
        )
        try:
            return _valider_diagnostic_retour_en_transaction(
                retour=retour,
                employe_it=employe_it,
                verdict_diagnostic=verdict_diagnostic,
                commentaire_it=commentaire_it,
                compteur_inv_fin=compteur_inv_fin,
                prelecture_snmp=prelecture_snmp,
            )
        except _PrelectureSnmpObsolete:
            continue
    raise _DiagnosticConcurrentError()
