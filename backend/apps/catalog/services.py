import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.catalog.selectors import (
    CACHE_KEY_DEPT_ASSETS,
    CACHE_KEY_TYPES_CONS_LIST,
    CACHE_KEY_TYPES_INV_LIST,
)
from apps.organization.models import Departement

_UNSET = object()
_BULK_CREATE_BATCH_SIZE = 500
_DELETE_BATCH_SIZE = 500
_TYPE_INVESTISSEMENT_SUMMARY_FIELDS = frozenset(
    {"designation", "categorie", "marque", "reference", "unite_compteur"}
)

INVESTISSEMENT_TRANSITIONS: dict[str, set[str]] = {
    Investissement.Statut.EN_STOCK: {
        Investissement.Statut.AFFECTE,
        Investissement.Statut.EN_PANNE,
        Investissement.Statut.REFORME,
    },
    Investissement.Statut.AFFECTE: {
        Investissement.Statut.EN_STOCK,
        Investissement.Statut.EN_PANNE,
        Investissement.Statut.REFORME,
    },
    Investissement.Statut.EN_PANNE: {
        Investissement.Statut.EN_STOCK,
        Investissement.Statut.AFFECTE,
        Investissement.Statut.REFORME,
    },
    Investissement.Statut.REFORME: set(),
}

CONSOMMABLE_TRANSITIONS: dict[str, set[str]] = {
    Consommable.Statut.EN_STOCK: {
        Consommable.Statut.DOTE,
        Consommable.Statut.INSTALLE,
    },
    Consommable.Statut.DOTE: {
        Consommable.Statut.INSTALLE,
        Consommable.Statut.RETOURNE,
        Consommable.Statut.EN_STOCK,
    },
    Consommable.Statut.INSTALLE: {
        Consommable.Statut.RETOURNE,
        Consommable.Statut.CONSOMME,
    },
    Consommable.Statut.RETOURNE: {
        Consommable.Statut.CONSOMME,
        Consommable.Statut.EN_STOCK,
    },
    Consommable.Statut.CONSOMME: set(),
}


class CatalogCacheService:
    """Centralise l'invalidation des clés de cache du catalogue."""

    @staticmethod
    def invalidate_types_investissement() -> None:
        cache.delete(CACHE_KEY_TYPES_INV_LIST)

    @staticmethod
    def invalidate_types_consommable() -> None:
        cache.delete(CACHE_KEY_TYPES_CONS_LIST)

    @staticmethod
    def invalidate_departement_assets(*, departement_id: int | None) -> None:
        if departement_id is not None:
            cache.delete(CACHE_KEY_DEPT_ASSETS.format(departement_id=departement_id))


# Alias de module conservés pour les appelants existants (inventory, tracking, tests).
invalidate_types_investissement_cache = CatalogCacheService.invalidate_types_investissement
invalidate_types_consommable_cache = CatalogCacheService.invalidate_types_consommable
invalidate_departement_assets_cache = CatalogCacheService.invalidate_departement_assets


def _normalize_optional_code(value: str | None) -> str | None:
    """Convertit une chaîne vide ou blanche en None pour respecter les index uniques filtrés."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


CODE_INVENTAIRE_PREFIX = "INV"
CODE_INVENTAIRE_COUNTER_DIGITS = 4
_MODEL_SUFFIX_MAX_LENGTH = 40


def _model_code_suffix(reference: str) -> str:
    """Déduit un suffixe lisible du modèle à partir de sa référence constructeur.

    La marque (premier segment de la référence) est retirée quand elle existe :
    ``HP-M404DN`` donne ``M404DN`` et ``HP-PB450-G10`` donne ``PB450-G10``.
    """
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", reference or "").strip("-").upper()
    parts = [part for part in cleaned.split("-") if part]
    if not parts:
        return "MODEL"
    suffix = "-".join(parts[1:]) if len(parts) > 1 else parts[0]
    return suffix[:_MODEL_SUFFIX_MAX_LENGTH].strip("-") or "MODEL"


def _acquisition_year(date_acquisition: Any) -> int:
    """Retourne l'année d'acquisition, ou l'année courante si elle est absente."""
    if isinstance(date_acquisition, datetime):
        return date_acquisition.year
    if isinstance(date_acquisition, date):
        return date_acquisition.year
    if date_acquisition:
        parsed = parse_date(str(date_acquisition))
        if parsed is not None:
            return parsed.year
    return timezone.localdate().year


def generate_codes_inventaire(
    *,
    type_investissement: TypeInvestissement,
    date_acquisition: Any = None,
    quantite: int = 1,
) -> list[str]:
    """Génère ``quantite`` codes d'inventaire consécutifs.

    Les codes suivent le format ``INV-ANNEE-SUFFIXE-MODELE-NNNN``. Le compteur
    repart à 1 par couple (année, modèle) et suit le plus grand numéro déjà
    utilisé afin de rester stable en cas de suppression.
    """
    annee = _acquisition_year(date_acquisition)
    prefix = (
        f"{CODE_INVENTAIRE_PREFIX}-{annee}-"
        f"{_model_code_suffix(type_investissement.reference)}-"
    )
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    max_counter = 0
    existing_codes = Investissement.objects.filter(
        code_inventaire__startswith=prefix
    ).values_list("code_inventaire", flat=True)
    for code in existing_codes:
        match = pattern.match(code)
        if match is not None:
            max_counter = max(max_counter, int(match.group(1)))
    return [
        f"{prefix}{str(max_counter + offset).zfill(CODE_INVENTAIRE_COUNTER_DIGITS)}"
        for offset in range(1, max(1, quantite) + 1)
    ]


def generate_code_inventaire(
    *,
    type_investissement: TypeInvestissement,
    date_acquisition: Any = None,
) -> str:
    """Génère le prochain code d'inventaire ``INV-ANNEE-SUFFIXE-MODELE-NNNN``."""
    return generate_codes_inventaire(
        type_investissement=type_investissement,
        date_acquisition=date_acquisition,
        quantite=1,
    )[0]


def _validate_non_negative(value: int | None, field_label: str) -> None:
    if value is not None and value < 0:
        raise ValidationError(f"{field_label} doit être positif ou nul.")


def _schedule_departement_assets_invalidation(
    *, type_investissement_id: int, summary_changed: bool
) -> None:
    """Invalide les caches de parc exposant le résumé du type modifié."""
    if not summary_changed:
        return
    departement_ids = list(
        Investissement.objects.filter(type_investissement_id=type_investissement_id)
        .exclude(departement_actuel__isnull=True)
        .values_list("departement_actuel_id", flat=True)
        .distinct()
    )
    if not departement_ids:
        return

    def _invalidate() -> None:
        for departement_id in departement_ids:
            CatalogCacheService.invalidate_departement_assets(
                departement_id=departement_id
            )

    transaction.on_commit(_invalidate)


def _adjust_locked_stock(
    instance: TypeInvestissement | TypeConsommable,
    delta: int,
) -> None:
    """Ajuste le stock d'une fiche catalogue déjà verrouillée en base."""
    nouveau_stock = instance.quantite_stock_actuelle + delta
    if nouveau_stock < 0:
        raise ValidationError(
            f"Stock insuffisant pour {instance.designation} "
            f"(disponible : {instance.quantite_stock_actuelle}, demandé : {abs(delta)})."
        )
    instance.quantite_stock_actuelle = nouveau_stock
    instance.save(update_fields=["quantite_stock_actuelle", "updated_at"])


def _transferer_stock(ancien_type_id: int, nouveau_type_id: int) -> None:
    """Déplace une unité en stock d'un type d'investissement à l'autre (RG-02)."""
    # Verrouillage par clé croissante pour éviter les interblocages.
    for type_id in sorted((ancien_type_id, nouveau_type_id)):
        adjust_type_investissement_stock(
            type_investissement_id=type_id,
            delta=1 if type_id == nouveau_type_id else -1,
        )


def _apply_updates(instance: Any, allowed_fields: set[str], fields: dict[str, Any]) -> list[str]:
    """Applique les champs autorisés sur une instance et retourne la liste des champs modifiés."""
    updated_fields: list[str] = []
    for field, value in fields.items():
        if field not in allowed_fields:
            raise ValidationError(f"Champ non modifiable : {field}.")
        setattr(instance, field, value)
        updated_fields.append(field)
    return updated_fields




@transaction.atomic
def create_type_investissement(
    *,
    designation: str,
    categorie: str,
    marque: str,
    reference: str,
    unite_compteur: str = TypeInvestissement.UniteCompteur.AUCUN,
    seuil_alerte: int = 0,
) -> TypeInvestissement:
    """Crée une fiche catalogue de type d'investissement."""
    _validate_non_negative(seuil_alerte, "Le seuil d'alerte")

    type_inv = TypeInvestissement(
        designation=designation,
        categorie=categorie,
        marque=marque,
        reference=reference,
        unite_compteur=unite_compteur,
        seuil_alerte=seuil_alerte,
    )
    type_inv.full_clean()
    type_inv.save()

    transaction.on_commit(CatalogCacheService.invalidate_types_investissement)
    return type_inv


@transaction.atomic
def update_type_investissement(
    *,
    type_investissement: TypeInvestissement,
    **fields: Any,
) -> TypeInvestissement:
    """Met à jour une fiche catalogue de type d'investissement."""
    allowed_fields = {
        "designation",
        "categorie",
        "marque",
        "reference",
        "unite_compteur",
        "seuil_alerte",
    }
    if "seuil_alerte" in fields:
        _validate_non_negative(fields["seuil_alerte"], "Le seuil d'alerte")

    locked = TypeInvestissement.objects.select_for_update().get(pk=type_investissement.pk)
    updated_fields = _apply_updates(locked, allowed_fields, fields)
    if updated_fields:
        locked.full_clean()
        locked.save(update_fields=[*updated_fields, "updated_at"])
        transaction.on_commit(CatalogCacheService.invalidate_types_investissement)
        _schedule_departement_assets_invalidation(
            type_investissement_id=locked.pk,
            summary_changed=bool(_TYPE_INVESTISSEMENT_SUMMARY_FIELDS.intersection(updated_fields)),
        )
    return locked


@transaction.atomic
def adjust_type_investissement_stock(
    *,
    type_investissement_id: int,
    delta: int,
) -> TypeInvestissement:
    """Incrémente ou décrémente atomiquement le stock global d'un type d'investissement."""
    locked = TypeInvestissement.objects.select_for_update().get(pk=type_investissement_id)
    if delta == 0:
        return locked
    _adjust_locked_stock(locked, delta)
    transaction.on_commit(CatalogCacheService.invalidate_types_investissement)
    return locked


@transaction.atomic
def set_type_investissement_compatibilites(
    *,
    type_investissement: TypeInvestissement,
    type_consommables: Iterable[TypeConsommable],
) -> list[Compatibilite]:
    """Remplace les règles de compatibilité d'un type d'investissement."""
    locked = TypeInvestissement.objects.select_for_update().get(pk=type_investissement.pk)
    target_ids = {cons.pk for cons in type_consommables}

    existing = dict(
        Compatibilite.objects.filter(type_investissement=locked).values_list(
            "type_consommable_id", "id"
        )
    )
    to_delete_ids = [
        pk for cons_id, pk in existing.items() if cons_id not in target_ids
    ]
    for start in range(0, len(to_delete_ids), _DELETE_BATCH_SIZE):
        Compatibilite.objects.filter(
            pk__in=to_delete_ids[start : start + _DELETE_BATCH_SIZE]
        ).delete()

    to_create = [
        Compatibilite(type_investissement=locked, type_consommable_id=cons_id)
        for cons_id in target_ids - existing.keys()
    ]
    if to_create:
        Compatibilite.objects.bulk_create(to_create, batch_size=_BULK_CREATE_BATCH_SIZE)

    return list(
        Compatibilite.objects.select_related("type_investissement", "type_consommable")
        .filter(type_investissement=locked)
        .order_by("type_consommable__designation")
    )


@transaction.atomic
def add_compatibilite(
    *,
    type_investissement: TypeInvestissement,
    type_consommable: TypeConsommable,
) -> Compatibilite:
    """Ajoute une règle de compatibilité si elle n'existe pas déjà."""
    compatibilite, _ = Compatibilite.objects.get_or_create(
        type_investissement=type_investissement,
        type_consommable=type_consommable,
    )
    return compatibilite


@transaction.atomic
def remove_compatibilite(
    *,
    type_investissement: TypeInvestissement,
    type_consommable: TypeConsommable,
) -> None:
    """Supprime une règle de compatibilité existante."""
    Compatibilite.objects.filter(
        type_investissement=type_investissement,
        type_consommable=type_consommable,
    ).delete()



@transaction.atomic
def create_type_consommable(
    *,
    designation: str,
    categorie: str,
    reference: str,
    unite_mesure: str,
    unite_usage: str = TypeConsommable.UniteUsage.AUCUN,
    rendement_theorique: int | None = None,
    est_tracable_unitairement: bool = True,
    seuil_alerte: int = 0,
) -> TypeConsommable:
    """Crée une fiche catalogue de type de consommable."""
    _validate_non_negative(seuil_alerte, "Le seuil d'alerte")
    if rendement_theorique is not None and rendement_theorique <= 0:
        raise ValidationError("Le rendement théorique doit être strictement positif.")

    type_cons = TypeConsommable(
        designation=designation,
        categorie=categorie,
        reference=reference,
        unite_mesure=unite_mesure,
        unite_usage=unite_usage,
        rendement_theorique=rendement_theorique,
        est_tracable_unitairement=est_tracable_unitairement,
        seuil_alerte=seuil_alerte,
    )
    type_cons.full_clean()
    type_cons.save()

    transaction.on_commit(CatalogCacheService.invalidate_types_consommable)
    return type_cons


@transaction.atomic
def update_type_consommable(
    *,
    type_consommable: TypeConsommable,
    **fields: Any,
) -> TypeConsommable:
    """Met à jour une fiche catalogue de type de consommable."""
    allowed_fields = {
        "designation",
        "categorie",
        "reference",
        "unite_mesure",
        "unite_usage",
        "rendement_theorique",
        "est_tracable_unitairement",
        "seuil_alerte",
    }
    if "seuil_alerte" in fields:
        _validate_non_negative(fields["seuil_alerte"], "Le seuil d'alerte")
    if (
        "rendement_theorique" in fields
        and fields["rendement_theorique"] is not None
        and fields["rendement_theorique"] <= 0
    ):
        raise ValidationError("Le rendement théorique doit être strictement positif.")

    locked = TypeConsommable.objects.select_for_update().get(pk=type_consommable.pk)
    if (
        "est_tracable_unitairement" in fields
        and fields["est_tracable_unitairement"] != locked.est_tracable_unitairement
        and (locked.quantite_stock_actuelle or locked.consommables.exists())
    ):
        raise ValidationError(
            {
                "est_tracable_unitairement": (
                    "La traçabilité ne peut plus changer : ce type a du stock ou "
                    "des unités physiques enregistrées (RG-02)."
                )
            }
        )
    updated_fields = _apply_updates(locked, allowed_fields, fields)
    if updated_fields:
        locked.full_clean()
        locked.save(update_fields=[*updated_fields, "updated_at"])
        transaction.on_commit(CatalogCacheService.invalidate_types_consommable)
    return locked


@transaction.atomic
def adjust_type_consommable_stock(
    *,
    type_consommable_id: int,
    delta: int,
) -> TypeConsommable:
    """Incrémente ou décrémente atomiquement le stock global d'un type de consommable."""
    locked = TypeConsommable.objects.select_for_update().get(pk=type_consommable_id)
    if delta == 0:
        return locked
    _adjust_locked_stock(locked, delta)
    transaction.on_commit(CatalogCacheService.invalidate_types_consommable)
    return locked




@transaction.atomic
def create_investissement(
    *,
    type_investissement: TypeInvestissement,
    date_acquisition: Any,
    code_inventaire: str | None = None,
    numero_serie: str | None = None,
    departement_actuel: Departement | None = None,
    compteur_actuel: int | None = None,
    adresse_ip: str | None = None,
    snmp_actif: bool = False,
    snmp_port: int = 161,
    snmp_version: str = "v2c",
    snmp_community: str = "",
    snmp_oid_compteur: str = "",
) -> Investissement:
    """Enregistre un nouvel équipement physique et met à jour le stock si en magasin IT.

    Le code d'inventaire est généré automatiquement lorsqu'il n'est pas fourni.
    """
    _validate_non_negative(compteur_actuel, "Le compteur actuel")
    locked_type = TypeInvestissement.objects.select_for_update().get(
        pk=type_investissement.pk
    )
    resolved_code = _normalize_optional_code(code_inventaire) or generate_code_inventaire(
        type_investissement=locked_type,
        date_acquisition=date_acquisition,
    )

    statut = (
        Investissement.Statut.AFFECTE
        if departement_actuel is not None
        else Investissement.Statut.EN_STOCK
    )
    inv = Investissement(
        type_investissement=locked_type,
        departement_actuel=departement_actuel,
        code_inventaire=resolved_code,
        numero_serie=_normalize_optional_code(numero_serie),
        date_acquisition=date_acquisition,
        statut=statut,
        compteur_actuel=compteur_actuel,
        adresse_ip=adresse_ip,
        snmp_actif=snmp_actif,
        snmp_port=snmp_port,
        snmp_version=snmp_version,
        snmp_community=snmp_community or "",
        snmp_oid_compteur=snmp_oid_compteur or "",
    )
    inv.full_clean()
    inv.save()

    if statut == Investissement.Statut.EN_STOCK:
        _adjust_locked_stock(locked_type, 1)
        transaction.on_commit(CatalogCacheService.invalidate_types_investissement)
    elif departement_actuel is not None:
        dept_id = departement_actuel.pk
        transaction.on_commit(
            lambda: CatalogCacheService.invalidate_departement_assets(
                departement_id=dept_id
            )
        )

    return inv


@transaction.atomic
def update_investissement(
    *,
    investissement: Investissement,
    **fields: Any,
) -> Investissement:
    """Met à jour les informations descriptives d'un équipement physique."""
    allowed_fields = {
        "type_investissement",
        "code_inventaire",
        "numero_serie",
        "date_acquisition",
        "compteur_actuel",
        "adresse_ip",
        "snmp_actif",
        "snmp_port",
        "snmp_version",
        "snmp_community",
        "snmp_oid_compteur",
    }
    if "compteur_actuel" in fields:
        _validate_non_negative(fields["compteur_actuel"], "Le compteur actuel")
    if "numero_serie" in fields:
        fields["numero_serie"] = _normalize_optional_code(fields["numero_serie"])
    for text_field in ("snmp_community", "snmp_oid_compteur"):
        if text_field in fields:
            fields[text_field] = (fields[text_field] or "").strip()

    locked = Investissement.objects.select_for_update().get(pk=investissement.pk)
    ancien_type_id = locked.type_investissement_id
    updated_fields = _apply_updates(locked, allowed_fields, fields)
    if updated_fields:
        locked.full_clean()
        locked.save(update_fields=[*updated_fields, "updated_at"])
        if (
            locked.type_investissement_id != ancien_type_id
            and locked.statut == Investissement.Statut.EN_STOCK
        ):
            _transferer_stock(ancien_type_id, locked.type_investissement_id)
        if "numero_serie" in updated_fields or "adresse_ip" in updated_fields:
            from django.utils import timezone as _timezone

            from apps.tracking.models import NotificationAlerte

            NotificationAlerte.objects.filter(
                investissement=locked,
                est_resolue=False,
            ).update(
                est_resolue=True,
                est_lue=True,
                date_resolution=_timezone.now(),
                updated_at=_timezone.now(),
            )
        if locked.departement_actuel_id is not None:
            dept_id = locked.departement_actuel_id
            transaction.on_commit(
                lambda: CatalogCacheService.invalidate_departement_assets(
                    departement_id=dept_id
                )
            )
    return locked


class StatutTransitionService:
    """Squelette OO d'une transition de statut avec synchronisation du stock."""

    transitions: dict[str, set[str]]
    en_stock_statut: str
    same_statut_message: str

    def __init__(self, instance):
        self.instance = instance

    @transaction.atomic
    def execute(self, *, new_statut: str, **options: Any):
        self._validate_options(**options)
        locked = self._lock_entity()
        old_statut = locked.statut

        if new_statut == old_statut:
            raise ValidationError(self.same_statut_message.format(statut=new_statut))
        allowed_targets = self.transitions.get(old_statut, set())
        if new_statut not in allowed_targets:
            raise ValidationError(
                f"Transition de statut interdite : {old_statut} → {new_statut}."
            )

        context = self._capture_context(locked)
        update_fields = self._apply_transition(locked, new_statut, **options)
        locked.full_clean()
        locked.save(update_fields=[*update_fields, "updated_at"])

        stock_changed = self._sync_stock(locked, old_statut, new_statut)
        self._schedule_invalidation(locked, context, stock_changed)
        return locked

    def _validate_options(self, **options: Any) -> None:
        return None

    def _lock_entity(self):
        raise NotImplementedError

    def _capture_context(self, locked):
        return None

    def _apply_transition(self, locked, new_statut: str, **options: Any) -> list[str]:
        raise NotImplementedError

    def _sync_stock(self, locked, old_statut: str, new_statut: str) -> bool:
        if old_statut == self.en_stock_statut and new_statut != self.en_stock_statut:
            delta = -1
        elif old_statut != self.en_stock_statut and new_statut == self.en_stock_statut:
            delta = 1
        else:
            return False
        self._apply_stock_delta(locked, delta)
        return True

    def _apply_stock_delta(self, locked, delta: int) -> None:
        raise NotImplementedError

    def _schedule_invalidation(self, locked, context, stock_changed: bool) -> None:
        raise NotImplementedError


class InvestissementStatutTransitionService(StatutTransitionService):
    """Transition de statut d'un équipement physique."""

    transitions = INVESTISSEMENT_TRANSITIONS
    en_stock_statut = Investissement.Statut.EN_STOCK
    same_statut_message = "L'investissement est déjà au statut {statut}."

    def _lock_entity(self) -> Investissement:
        return (
            Investissement.objects.select_for_update()
            .select_related("type_investissement")
            .get(pk=self.instance.pk)
        )

    def _capture_context(self, locked: Investissement) -> int | None:
        return locked.departement_actuel_id

    def _apply_transition(
        self,
        locked: Investissement,
        new_statut: str,
        *,
        departement_actuel: Departement | None | object = _UNSET,
    ) -> list[str]:
        old_dept_id = locked.departement_actuel_id
        if new_statut == Investissement.Statut.AFFECTE:
            if departement_actuel is _UNSET or departement_actuel is None:
                if old_dept_id is None:
                    raise ValidationError(
                        "Un département destinataire est requis pour passer au statut AFFECTE."
                    )
            else:
                locked.departement_actuel = departement_actuel
        elif new_statut == Investissement.Statut.EN_STOCK:
            locked.departement_actuel = None
        elif departement_actuel is not _UNSET:
            locked.departement_actuel = departement_actuel

        locked.statut = new_statut
        return ["statut", "departement_actuel"]

    def _apply_stock_delta(self, locked: Investissement, delta: int) -> None:
        locked_type = TypeInvestissement.objects.select_for_update().get(
            pk=locked.type_investissement_id
        )
        _adjust_locked_stock(locked_type, delta)

    def _schedule_invalidation(
        self, locked: Investissement, context: int | None, stock_changed: bool
    ) -> None:
        old_dept_id = context
        new_dept_id = locked.departement_actuel_id

        def _invalidate_caches() -> None:
            if stock_changed:
                CatalogCacheService.invalidate_types_investissement()
            CatalogCacheService.invalidate_departement_assets(
                departement_id=old_dept_id
            )
            if new_dept_id != old_dept_id:
                CatalogCacheService.invalidate_departement_assets(
                    departement_id=new_dept_id
                )

        transaction.on_commit(_invalidate_caches)


class ConsommableStatutTransitionService(StatutTransitionService):
    """Transition de statut d'un consommable physique traçable."""

    transitions = CONSOMMABLE_TRANSITIONS
    en_stock_statut = Consommable.Statut.EN_STOCK
    same_statut_message = "Le consommable est déjà au statut {statut}."

    def _validate_options(self, *, usage_declare: int | None = None, **_) -> None:
        if usage_declare is not None:
            _validate_non_negative(usage_declare, "L'usage déclaré")

    def _lock_entity(self) -> Consommable:
        # Ordre de verrouillage homogène avec les autres flux : type puis pièce.
        locked_type = TypeConsommable.objects.select_for_update().get(
            pk=self.instance.type_consommable_id
        )
        locked = Consommable.objects.select_for_update().get(pk=self.instance.pk)
        locked.type_consommable = locked_type
        return locked

    def _apply_transition(
        self,
        locked: Consommable,
        new_statut: str,
        *,
        usage_declare: int | None = None,
    ) -> list[str]:
        locked.statut = new_statut
        update_fields = ["statut"]
        if usage_declare is not None:
            locked.usage_declare = usage_declare
            update_fields.append("usage_declare")
        return update_fields

    def _apply_stock_delta(self, locked: Consommable, delta: int) -> None:
        _adjust_locked_stock(locked.type_consommable, delta)

    def _schedule_invalidation(
        self, locked: Consommable, context: None, stock_changed: bool
    ) -> None:
        if stock_changed:
            transaction.on_commit(CatalogCacheService.invalidate_types_consommable)


def change_investissement_statut(
    *,
    investissement: Investissement,
    new_statut: str,
    departement_actuel: Departement | None | object = _UNSET,
) -> Investissement:
    """Effectue une transition d'état stricte sur un investissement et synchronise le stock."""
    return InvestissementStatutTransitionService(investissement).execute(
        new_statut=new_statut,
        departement_actuel=departement_actuel,
    )


@transaction.atomic
def update_investissement_compteur(
    *,
    investissement_id: int,
    nouveau_compteur: int,
) -> Investissement:
    """Met à jour le compteur d'usage d'un équipement en garantissant sa croissance."""
    _validate_non_negative(nouveau_compteur, "Le compteur actuel")
    locked = Investissement.objects.select_for_update().get(pk=investissement_id)

    if locked.compteur_actuel is not None and nouveau_compteur < locked.compteur_actuel:
        raise ValidationError(
            f"Le nouveau compteur ({nouveau_compteur}) ne peut pas être inférieur "
            f"au compteur actuel ({locked.compteur_actuel})."
        )

    locked.compteur_actuel = nouveau_compteur
    locked.save(update_fields=["compteur_actuel", "updated_at"])

    if locked.departement_actuel_id is not None:
        dept_id = locked.departement_actuel_id
        transaction.on_commit(
            lambda: CatalogCacheService.invalidate_departement_assets(
                departement_id=dept_id
            )
        )
    return locked




@transaction.atomic
def create_consommable(
    *,
    type_consommable: TypeConsommable,
    code_barre_lot: str | None = None,
    usage_declare: int | None = None,
) -> Consommable:
    """Enregistre un consommable traçable unitairement et incrémente son stock."""
    _validate_non_negative(usage_declare, "L'usage déclaré")
    locked_type = TypeConsommable.objects.select_for_update().get(pk=type_consommable.pk)

    if not locked_type.est_tracable_unitairement:
        raise ValidationError(
            f"Le type de consommable '{locked_type.designation}' n'est pas traçable unitairement."
        )

    cons = Consommable(
        type_consommable=locked_type,
        code_barre_lot=_normalize_optional_code(code_barre_lot),
        statut=Consommable.Statut.EN_STOCK,
        usage_declare=usage_declare,
    )
    cons.full_clean()
    cons.save()

    _adjust_locked_stock(locked_type, 1)
    transaction.on_commit(CatalogCacheService.invalidate_types_consommable)
    return cons


@transaction.atomic
def update_consommable(
    *,
    consommable: Consommable,
    **fields: Any,
) -> Consommable:
    """Met à jour les informations descriptives d'un consommable physique."""
    allowed_fields = {"code_barre_lot", "usage_declare"}
    if "usage_declare" in fields:
        _validate_non_negative(fields["usage_declare"], "L'usage déclaré")
    if "code_barre_lot" in fields:
        fields["code_barre_lot"] = _normalize_optional_code(fields["code_barre_lot"])

    locked = (
        Consommable.objects.select_for_update()
        .select_related("type_consommable")
        .get(pk=consommable.pk)
    )
    updated_fields = _apply_updates(locked, allowed_fields, fields)
    if updated_fields:
        locked.full_clean()
        locked.save(update_fields=[*updated_fields, "updated_at"])
    return locked


def change_consommable_statut(
    *,
    consommable: Consommable,
    new_statut: str,
    usage_declare: int | None = None,
) -> Consommable:
    """Effectue une transition d'état stricte sur un consommable et synchronise le stock."""
    return ConsommableStatutTransitionService(consommable).execute(
        new_statut=new_statut,
        usage_declare=usage_declare,
    )
