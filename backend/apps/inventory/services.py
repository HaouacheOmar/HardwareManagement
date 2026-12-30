"""Services métier des mouvements de stock.

Toutes les écritures passent par ce module et s'exécutent dans une transaction
unique avec verrouillage pessimiste (``select_for_update``). Les services de
``apps.catalog`` restent seuls responsables de la cohérence des stocks globaux
et des statuts des objets physiques (RG-02).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Model, QuerySet

from apps.catalog.models import (
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.catalog.services import (
    adjust_type_consommable_stock,
    change_consommable_statut,
    change_investissement_statut,
    create_consommable,
    create_investissement,
    invalidate_departement_assets_cache,
    invalidate_types_consommable_cache,
    invalidate_types_investissement_cache,
)
from apps.core.cache import CacheKeys, invalidate
from apps.core.exceptions import (
    BusinessLogicError,
    ServiceITRequisError,
    StockInsuffisantError,
    TransitionStatutInvalideError,
)
from apps.organization.models import Departement, Employe

from .models import (
    Affectation,
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)

_BATCH_SIZE = 500


def _par_lots(
    valeurs: Sequence[int], taille: int = _BATCH_SIZE
) -> Iterable[Sequence[int]]:
    """Découpe une séquence d'identifiants pour respecter la limite SQL Server."""
    for debut in range(0, len(valeurs), taille):
        yield valeurs[debut : debut + taille]


class MouvementCacheService:
    """Centralise l'invalidation des caches dépendants d'un mouvement."""

    @staticmethod
    def invalider(*, departement_ids: Iterable[int | None] = ()) -> None:
        """Invalide les caches dépendants, uniquement après commit."""
        invalidate_types_investissement_cache()
        invalidate_types_consommable_cache()
        for departement_id in {
            dept_id for dept_id in departement_ids if dept_id
        }:
            invalidate_departement_assets_cache(departement_id=departement_id)
        invalidate(CacheKeys.DASHBOARD_IT_SUMMARY)


class _MouvementService:
    """Contrôles communs et verrouillage déterministe des mouvements."""

    @staticmethod
    def _assert_it_operator(operateur_it: Employe) -> None:
        """Vérifie que l'opérateur est un compte actif du service informatique."""
        departement = getattr(operateur_it, "departement", None)
        if not getattr(operateur_it, "est_actif", False) or not (
            departement and departement.est_service_it
        ):
            raise ServiceITRequisError(
                "L'opérateur doit être un compte actif du service informatique."
            )

    @staticmethod
    def _assert_it_source(dept_source: Departement) -> None:
        """RG-01 : le département émetteur d'un mouvement doit être le service IT."""
        if not dept_source.est_service_it:
            raise ServiceITRequisError(
                "Le département émetteur doit être le service informatique (RG-01)."
            )

    @staticmethod
    def _assert_distinct_departments(
        dept_source: Departement, dept_destinataire: Departement
    ) -> None:
        if dept_source.pk == dept_destinataire.pk:
            raise BusinessLogicError(
                "Le département destinataire doit être différent du département émetteur.",
                code="departement_destinataire_invalide",
            )

    @staticmethod
    def _catalog_error(exc: DjangoValidationError) -> BusinessLogicError:
        """Traduit une erreur de validation du catalogue en erreur métier."""
        message = exc.messages[0] if exc.messages else str(exc)
        return BusinessLogicError(message, code="catalogue_invalide")

    @staticmethod
    def _lock_by_ids(
        model: type[Model],
        identifiants: Iterable[int],
        *,
        queryset: QuerySet | None = None,
    ) -> list:
        """Verrouille les instances par lots triés sur la clé primaire.

        Le tri croissant garantit un ordre d'acquisition déterministe entre
        transactions concurrentes, et le découpage évite de dépasser la limite
        de paramètres SQL Server.
        """
        ids_tries = sorted(identifiants)
        base_queryset = queryset if queryset is not None else model.objects.all()
        verrouilles: list = []
        for lot in _par_lots(ids_tries):
            verrouilles.extend(
                base_queryset.select_for_update()
                .filter(pk__in=lot)
                .order_by("pk")
            )
        return verrouilles

    @staticmethod
    def _planifier_invalidation(
        departement_ids: Iterable[int | None] = (),
    ) -> None:
        ids = tuple(departement_ids)
        transaction.on_commit(
            lambda: MouvementCacheService.invalider(departement_ids=ids)
        )


class ApprovisionnementService(_MouvementService):
    """Enregistrement d'une entrée de stock (stockage initial ou restockage)."""

    @transaction.atomic
    def enregistrer(
        self,
        *,
        operateur_it: Employe,
        type_mouvement: str,
        quantite_ajoutee: int,
        type_investissement: TypeInvestissement | None = None,
        type_consommable: TypeConsommable | None = None,
        observation: str | None = None,
        equipements: Iterable[Mapping[str, Any]] | None = None,
        consommables: Iterable[Mapping[str, Any]] | None = None,
    ) -> Approvisionnement:
        self._assert_it_operator(operateur_it)

        equipements = list(equipements or [])
        consommables = list(consommables or [])

        if (type_investissement is None) == (type_consommable is None):
            raise BusinessLogicError(
                "Vous devez cibler exactement un type d'investissement ou un type "
                "de consommable.",
                code="cible_approvisionnement_invalide",
            )
        if type_mouvement not in Approvisionnement.TypeMouvement.values:
            raise BusinessLogicError(
                f"Type de mouvement inconnu : {type_mouvement}.",
                code="type_mouvement_invalide",
            )
        if quantite_ajoutee is None or quantite_ajoutee <= 0:
            raise BusinessLogicError(
                "La quantité ajoutée doit être strictement positive.",
                code="quantite_invalide",
            )

        if type_investissement is not None:
            approvisionnement = self._enregistrer_investissement(
                operateur_it=operateur_it,
                type_mouvement=type_mouvement,
                quantite_ajoutee=quantite_ajoutee,
                type_investissement=type_investissement,
                equipements=equipements,
                consommables=consommables,
                observation=observation,
            )
        else:
            approvisionnement = self._enregistrer_consommable(
                operateur_it=operateur_it,
                type_mouvement=type_mouvement,
                quantite_ajoutee=quantite_ajoutee,
                type_consommable=type_consommable,
                equipements=equipements,
                consommables=consommables,
                observation=observation,
            )

        transaction.on_commit(MouvementCacheService.invalider)
        return approvisionnement

    def _enregistrer_investissement(
        self,
        *,
        operateur_it: Employe,
        type_mouvement: str,
        quantite_ajoutee: int,
        type_investissement: TypeInvestissement,
        equipements: list[Mapping[str, Any]],
        consommables: list[Mapping[str, Any]],
        observation: str | None,
    ) -> Approvisionnement:
        if consommables:
            raise BusinessLogicError(
                "Un approvisionnement d'investissement ne peut pas contenir de "
                "consommables.",
                code="cible_approvisionnement_invalide",
            )
        if len(equipements) != quantite_ajoutee:
            raise BusinessLogicError(
                "Le nombre d'équipements fournis doit être égal à la quantité ajoutée.",
                code="quantite_incoherente",
            )

        locked_type = TypeInvestissement.objects.select_for_update().get(
            pk=type_investissement.pk
        )
        for equipement in equipements:
            try:
                create_investissement(
                    type_investissement=locked_type,
                    code_inventaire=equipement["code_inventaire"],
                    date_acquisition=equipement.get("date_acquisition") or date.today(),
                    numero_serie=equipement.get("numero_serie"),
                    compteur_actuel=equipement.get("compteur_actuel"),
                )
            except DjangoValidationError as exc:
                raise self._catalog_error(exc) from exc

        return Approvisionnement.objects.create(
            employe_operateur=operateur_it,
            type_investissement=locked_type,
            type_consommable=None,
            type_mouvement=type_mouvement,
            quantite_ajoutee=quantite_ajoutee,
            observation=observation,
        )

    def _enregistrer_consommable(
        self,
        *,
        operateur_it: Employe,
        type_mouvement: str,
        quantite_ajoutee: int,
        type_consommable: TypeConsommable,
        equipements: list[Mapping[str, Any]],
        consommables: list[Mapping[str, Any]],
        observation: str | None,
    ) -> Approvisionnement:
        if equipements:
            raise BusinessLogicError(
                "Un approvisionnement de consommable ne peut pas contenir "
                "d'équipements.",
                code="cible_approvisionnement_invalide",
            )

        locked_type = TypeConsommable.objects.select_for_update().get(
            pk=type_consommable.pk
        )

        if locked_type.est_tracable_unitairement:
            if len(consommables) != quantite_ajoutee:
                raise BusinessLogicError(
                    "Le nombre d'unités fournies doit être égal à la quantité ajoutée.",
                    code="quantite_incoherente",
                )
            for unite in consommables:
                try:
                    create_consommable(
                        type_consommable=locked_type,
                        code_barre_lot=unite.get("code_barre_lot"),
                    )
                except DjangoValidationError as exc:
                    raise self._catalog_error(exc) from exc
        else:
            if consommables:
                raise BusinessLogicError(
                    "Un consommable non traçable unitairement ne peut pas créer "
                    "d'unités physiques.",
                    code="unites_non_tracables",
                )
            adjust_type_consommable_stock(
                type_consommable_id=locked_type.pk,
                delta=quantite_ajoutee,
            )

        return Approvisionnement.objects.create(
            employe_operateur=operateur_it,
            type_investissement=None,
            type_consommable=locked_type,
            type_mouvement=type_mouvement,
            quantite_ajoutee=quantite_ajoutee,
            observation=observation,
        )


class AffectationService(_MouvementService):
    """Création d'un bon de transfert d'équipements (UC-04)."""

    @transaction.atomic
    def creer(
        self,
        *,
        operateur_it: Employe,
        dept_source: Departement,
        dept_destinataire: Departement,
        employe_transmetteur: str,
        investissements: Iterable[Investissement],
        observation: str | None = None,
    ) -> Affectation:
        self._assert_it_operator(operateur_it)
        self._assert_it_source(dept_source)
        self._assert_distinct_departments(dept_source, dept_destinataire)

        investissements = list(investissements)
        if not investissements:
            raise BusinessLogicError(
                "Au moins un investissement doit être affecté.",
                code="affectation_vide",
            )

        identifiants = [investissement.pk for investissement in investissements]
        if len(set(identifiants)) != len(identifiants):
            raise BusinessLogicError(
                "La liste des investissements contient des doublons.",
                code="doublons_investissements",
            )

        verrouilles = self._lock_by_ids(
            Investissement,
            identifiants,
            queryset=Investissement.objects.select_related("type_investissement"),
        )
        if len(verrouilles) != len(identifiants):
            raise BusinessLogicError(
                "Un ou plusieurs investissements sont introuvables.",
                code="investissement_introuvable",
            )

        for investissement in verrouilles:
            self._assert_disponible(investissement)

        affectation = Affectation.objects.create(
            dept_source=dept_source,
            dept_destinataire=dept_destinataire,
            employe_operateur=operateur_it,
            employe_transmetteur=(employe_transmetteur or "").strip(),
            observation=observation,
        )
        LigneAffectation.objects.bulk_create(
            [
                LigneAffectation(
                    affectation=affectation,
                    investissement=investissement,
                )
                for investissement in verrouilles
            ],
            batch_size=_BATCH_SIZE,
        )

        # Les types sont verrouillés dans un ordre croissant pour éviter les
        # cycles AB/BA entre deux affectations concurrentes.
        for investissement in sorted(
            verrouilles,
            key=lambda inv: (inv.type_investissement_id, inv.pk),
        ):
            try:
                change_investissement_statut(
                    investissement=investissement,
                    new_statut=Investissement.Statut.AFFECTE,
                    departement_actuel=dept_destinataire,
                )
            except DjangoValidationError as exc:
                raise self._catalog_error(exc) from exc

        self._planifier_invalidation((dept_source.pk, dept_destinataire.pk))
        return affectation

    @staticmethod
    def _assert_disponible(investissement: Investissement) -> None:
        if investissement.statut != Investissement.Statut.EN_STOCK:
            raise TransitionStatutInvalideError(
                f"L'investissement {investissement.code_inventaire} n'est pas "
                f"disponible en stock (statut actuel : {investissement.statut})."
            )


@dataclass(frozen=True)
class _LigneDotationValidee:
    """Ligne de dotation validée et verrouillée avant écriture."""

    type_consommable: TypeConsommable
    quantite_dotee: int
    unites: tuple[Consommable, ...] = ()


class DotationService(_MouvementService):
    """Création d'un bon de distribution de consommables (UC-05)."""

    @transaction.atomic
    def creer(
        self,
        *,
        operateur_it: Employe,
        dept_source: Departement,
        dept_destinataire: Departement,
        employe_transmetteur: str,
        lignes: Iterable[Mapping[str, Any]],
        observation: str | None = None,
    ) -> Dotation:
        self._assert_it_operator(operateur_it)
        self._assert_it_source(dept_source)
        self._assert_distinct_departments(dept_source, dept_destinataire)

        lignes = list(lignes)
        if not lignes:
            raise BusinessLogicError(
                "Au moins une ligne de consommable doit être dotée.",
                code="dotation_vide",
            )

        identifiants_types = [ligne["type_consommable"].pk for ligne in lignes]
        if len(set(identifiants_types)) != len(identifiants_types):
            raise BusinessLogicError(
                "Chaque type de consommable ne peut apparaître qu'une seule fois "
                "par dotation.",
                code="doublons_types_consommable",
            )

        types_verrouilles = self._lock_types_consommable(identifiants_types)
        lignes_validees = [
            self._valider_ligne(ligne, types_verrouilles) for ligne in lignes
        ]

        dotation = Dotation.objects.create(
            dept_source=dept_source,
            dept_destinataire=dept_destinataire,
            employe_operateur=operateur_it,
            employe_transmetteur=(employe_transmetteur or "").strip(),
            observation=observation,
        )
        self._appliquer_lignes(dotation, lignes_validees)

        self._planifier_invalidation((dept_source.pk, dept_destinataire.pk))
        return dotation

    def _lock_types_consommable(
        self, identifiants_types: list[int]
    ) -> dict[int, TypeConsommable]:
        verrouilles = self._lock_by_ids(TypeConsommable, identifiants_types)
        par_id = {locked_type.pk: locked_type for locked_type in verrouilles}
        for identifiant in identifiants_types:
            if identifiant not in par_id:
                TypeConsommable.objects.get(pk=identifiant)
        return par_id

    def _valider_ligne(
        self,
        ligne: Mapping[str, Any],
        types_verrouilles: Mapping[int, TypeConsommable],
    ) -> _LigneDotationValidee:
        quantite_dotee = ligne["quantite_dotee"]
        unites = list(ligne.get("consommables") or [])

        if quantite_dotee is None or quantite_dotee <= 0:
            raise BusinessLogicError(
                "La quantité dotée doit être strictement positive.",
                code="quantite_invalide",
            )

        locked_type = types_verrouilles[ligne["type_consommable"].pk]
        if locked_type.quantite_stock_actuelle < quantite_dotee:
            raise StockInsuffisantError(
                f"Stock insuffisant pour {locked_type.designation} "
                f"(disponible : {locked_type.quantite_stock_actuelle}, "
                f"demandé : {quantite_dotee})."
            )

        if not locked_type.est_tracable_unitairement:
            if unites:
                raise BusinessLogicError(
                    f"Le consommable {locked_type.designation} n'est pas traçable "
                    "unitairement : aucune unité physique ne peut être fournie.",
                    code="unites_non_tracables",
                )
            return _LigneDotationValidee(
                type_consommable=locked_type,
                quantite_dotee=quantite_dotee,
            )

        if len(unites) != quantite_dotee:
            raise BusinessLogicError(
                f"Le nombre d'unités fournies pour {locked_type.designation} "
                f"doit être égal à la quantité dotée.",
                code="quantite_incoherente",
            )

        identifiants_unites = [unite.pk for unite in unites]
        if len(set(identifiants_unites)) != len(identifiants_unites):
            raise BusinessLogicError(
                "La liste des consommables contient des doublons.",
                code="doublons_consommables",
            )

        unites_verrouillees = self._lock_by_ids(Consommable, identifiants_unites)
        if len(unites_verrouillees) != len(identifiants_unites):
            raise BusinessLogicError(
                "Une ou plusieurs unités de consommable sont introuvables.",
                code="consommable_introuvable",
            )

        for unite in unites_verrouillees:
            if unite.type_consommable_id != locked_type.pk:
                raise BusinessLogicError(
                    f"Le consommable {unite} n'appartient pas au type "
                    f"{locked_type.designation}.",
                    code="consommable_incompatible",
                )
            if unite.statut != Consommable.Statut.EN_STOCK:
                raise TransitionStatutInvalideError(
                    f"Le consommable {unite} n'est pas disponible en stock "
                    f"(statut actuel : {unite.statut})."
                )

        return _LigneDotationValidee(
            type_consommable=locked_type,
            quantite_dotee=quantite_dotee,
            unites=tuple(unites_verrouillees),
        )

    def _appliquer_lignes(
        self,
        dotation: Dotation,
        lignes_validees: list[_LigneDotationValidee],
    ) -> None:
        LigneDotation.objects.bulk_create(
            [
                LigneDotation(
                    dotation=dotation,
                    type_consommable=ligne.type_consommable,
                    quantite_dotee=ligne.quantite_dotee,
                )
                for ligne in lignes_validees
            ],
            batch_size=_BATCH_SIZE,
        )

        attributions = [
            AttributionConsommable(dotation=dotation, consommable=unite)
            for ligne in lignes_validees
            for unite in ligne.unites
        ]
        if attributions:
            AttributionConsommable.objects.bulk_create(
                attributions,
                batch_size=_BATCH_SIZE,
            )

        for ligne in lignes_validees:
            if ligne.unites:
                for unite in ligne.unites:
                    try:
                        change_consommable_statut(
                            consommable=unite,
                            new_statut=Consommable.Statut.DOTE,
                        )
                    except DjangoValidationError as exc:
                        raise self._catalog_error(exc) from exc
            else:
                adjust_type_consommable_stock(
                    type_consommable_id=ligne.type_consommable.pk,
                    delta=-ligne.quantite_dotee,
                )


def enregistrer_approvisionnement(
    *,
    operateur_it: Employe,
    type_mouvement: str,
    quantite_ajoutee: int,
    type_investissement: TypeInvestissement | None = None,
    type_consommable: TypeConsommable | None = None,
    observation: str | None = None,
    equipements: Iterable[Mapping[str, Any]] | None = None,
    consommables: Iterable[Mapping[str, Any]] | None = None,
) -> Approvisionnement:
    """Enregistre une entrée de stock (stockage initial ou restockage).

    Pour un investissement, ``equipements`` décrit chaque appareil physique
    (code inventaire, numéro de série, date d'acquisition, compteur). Pour un
    consommable traçable unitairement, ``consommables`` décrit chaque pièce
    (code-barres / lot). Un consommable non traçable ne crée aucune pièce et
    incrémente directement le stock global.
    """
    return ApprovisionnementService().enregistrer(
        operateur_it=operateur_it,
        type_mouvement=type_mouvement,
        quantite_ajoutee=quantite_ajoutee,
        type_investissement=type_investissement,
        type_consommable=type_consommable,
        observation=observation,
        equipements=equipements,
        consommables=consommables,
    )


def creer_affectation(
    *,
    operateur_it: Employe,
    dept_source: Departement,
    dept_destinataire: Departement,
    employe_transmetteur: str,
    investissements: Iterable[Investissement],
    observation: str | None = None,
) -> Affectation:
    """Transfère des équipements du service IT vers un département (UC-04)."""
    return AffectationService().creer(
        operateur_it=operateur_it,
        dept_source=dept_source,
        dept_destinataire=dept_destinataire,
        employe_transmetteur=employe_transmetteur,
        investissements=investissements,
        observation=observation,
    )


def creer_dotation(
    *,
    operateur_it: Employe,
    dept_source: Departement,
    dept_destinataire: Departement,
    employe_transmetteur: str,
    lignes: Iterable[Mapping[str, Any]],
    observation: str | None = None,
) -> Dotation:
    """Distribue des consommables à un département (UC-05).

    Chaque ligne fournit ``type_consommable``, ``quantite_dotee`` et, pour un
    consommable traçable, la liste des pièces physiques ``consommables``.
    """
    return DotationService().creer(
        operateur_it=operateur_it,
        dept_source=dept_source,
        dept_destinataire=dept_destinataire,
        employe_transmetteur=employe_transmetteur,
        lignes=lignes,
        observation=observation,
    )
