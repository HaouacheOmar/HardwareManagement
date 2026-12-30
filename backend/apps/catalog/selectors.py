
from datetime import date

from django.core.cache import cache
from django.db.models import F, Prefetch, Q, QuerySet

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.core.date_filters import filter_by_date_range

CACHE_KEY_TYPES_INV_LIST = "catalog:types_inv:list"
CACHE_KEY_TYPES_CONS_LIST = "catalog:types_cons:list"
CACHE_KEY_DEPT_ASSETS = "catalog:dept:{departement_id}:assets"

TTL_CATALOG_LIST = 15 * 60  # 15 minutes
TTL_DEPT_ASSETS = 10 * 60  # 10 minutes




def list_types_investissement(
    *,
    categorie: str | None = None,
    marque: str | None = None,
    en_alerte: bool | None = None,
    search: str | None = None,
) -> QuerySet[TypeInvestissement] | list[TypeInvestissement]:
    """Retourne les types d'investissement, avec mise en cache Redis sans filtres."""
    has_filters = any(
        param is not None and param != ""
        for param in (categorie, marque, en_alerte, search)
    )

    if not has_filters:
        cached = cache.get(CACHE_KEY_TYPES_INV_LIST)
        if cached is not None:
            return cached

    qs = TypeInvestissement.objects.order_by("designation", "reference")

    if categorie:
        qs = qs.filter(categorie=categorie)
    if marque:
        qs = qs.filter(marque__iexact=marque)
    if en_alerte is True:
        qs = qs.filter(quantite_stock_actuelle__lte=F("seuil_alerte"))
    elif en_alerte is False:
        qs = qs.filter(quantite_stock_actuelle__gt=F("seuil_alerte"))
    if search:
        qs = qs.filter(
            Q(designation__icontains=search)
            | Q(marque__icontains=search)
            | Q(reference__icontains=search)
        )

    if not has_filters:
        results = list(qs)
        cache.set(CACHE_KEY_TYPES_INV_LIST, results, timeout=TTL_CATALOG_LIST)
        return results

    return qs


def get_type_investissement_by_id(
    *,
    type_investissement_id: int,
    include_compatibilites: bool = True,
) -> TypeInvestissement | None:
    """Retourne un type d'investissement, avec ses compatibilités si demandé."""
    qs = TypeInvestissement.objects.filter(pk=type_investissement_id)
    if include_compatibilites:
        qs = qs.prefetch_related(
            Prefetch(
                "consommables_compatibles",
                queryset=TypeConsommable.objects.only(
                    "id",
                    "designation",
                    "categorie",
                    "reference",
                    "unite_mesure",
                    "est_tracable_unitairement",
                ).order_by("designation"),
            )
        )
    return qs.first()


def list_compatibilites_for_type_investissement(
    *, type_investissement_id: int
) -> QuerySet[Compatibilite]:
    """Retourne les règles de compatibilité d'un type d'investissement sans N+1."""
    return (
        Compatibilite.objects.select_related(
            "type_investissement",
            "type_consommable",
        )
        .filter(type_investissement_id=type_investissement_id)
        .order_by("type_consommable__designation")
    )


def list_consommables_compatibles(
    *, type_investissement_id: int
) -> QuerySet[TypeConsommable]:
    """Retourne les types de consommables compatibles avec un type d'investissement."""
    return TypeConsommable.objects.filter(
        compatibilites__type_investissement_id=type_investissement_id
    ).order_by("designation")


def is_consommable_compatible(
    *, type_investissement_id: int, type_consommable_id: int
) -> bool:
    """Vérifie si un type de consommable est compatible avec un type d'investissement."""
    return Compatibilite.objects.filter(
        type_investissement_id=type_investissement_id,
        type_consommable_id=type_consommable_id,
    ).exists()


def list_types_consommable(
    *,
    categorie: str | None = None,
    est_tracable_unitairement: bool | None = None,
    en_alerte: bool | None = None,
    search: str | None = None,
) -> QuerySet[TypeConsommable] | list[TypeConsommable]:
    """Retourne les types de consommable, avec mise en cache Redis sans filtres."""
    has_filters = any(
        param is not None and param != ""
        for param in (categorie, est_tracable_unitairement, en_alerte, search)
    )

    if not has_filters:
        cached = cache.get(CACHE_KEY_TYPES_CONS_LIST)
        if cached is not None:
            return cached

    qs = TypeConsommable.objects.order_by("designation", "reference")

    if categorie:
        qs = qs.filter(categorie=categorie)
    if est_tracable_unitairement is not None:
        qs = qs.filter(est_tracable_unitairement=est_tracable_unitairement)
    if en_alerte is True:
        qs = qs.filter(quantite_stock_actuelle__lte=F("seuil_alerte"))
    elif en_alerte is False:
        qs = qs.filter(quantite_stock_actuelle__gt=F("seuil_alerte"))
    if search:
        qs = qs.filter(
            Q(designation__icontains=search) | Q(reference__icontains=search)
        )

    if not has_filters:
        results = list(qs)
        cache.set(CACHE_KEY_TYPES_CONS_LIST, results, timeout=TTL_CATALOG_LIST)
        return results

    return qs


def get_type_consommable_by_id(
    *, type_consommable_id: int
) -> TypeConsommable | None:
    """Retourne un type de consommable par son identifiant."""
    return TypeConsommable.objects.filter(pk=type_consommable_id).first()



def _base_investissement_queryset() -> QuerySet[Investissement]:
    """QuerySet de base avec jointures sur le type et le département détenteur."""
    return Investissement.objects.select_related(
        "type_investissement",
        "departement_actuel",
    )


def list_investissements_for_user(
    *,
    user,
    statut: str | None = None,
    type_investissement_id: int | None = None,
    departement_id: int | None = None,
    search: str | None = None,
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[Investissement]:
    """Liste les investissements visibles par l'utilisateur (scopé par département hors IT)."""
    qs = _base_investissement_queryset().order_by("-created_at", "code_inventaire")

    est_service_it = bool(
        getattr(getattr(user, "departement", None), "est_service_it", False)
    )
    if not est_service_it:
        qs = qs.filter(departement_actuel_id=user.departement_id)
    elif departement_id is not None:
        qs = qs.filter(departement_actuel_id=departement_id)

    if statut:
        qs = qs.filter(statut=statut)
    if type_investissement_id is not None:
        qs = qs.filter(type_investissement_id=type_investissement_id)
    if search:
        qs = qs.filter(
            Q(code_inventaire__icontains=search)
            | Q(numero_serie__icontains=search)
            | Q(type_investissement__designation__icontains=search)
            | Q(type_investissement__reference__icontains=search)
        )

    return filter_by_date_range(
        qs,
        "date_acquisition",
        date_debut,
        date_fin,
        datetime_field=False,
    )


def list_investissements_by_departement(
    *,
    departement_id: int,
    statut: str | None = None,
) -> QuerySet[Investissement] | list[Investissement]:
    """Retourne le parc d'équipements détenu par un département donné (caché si sans filtre)."""
    if statut is None:
        cache_key = CACHE_KEY_DEPT_ASSETS.format(departement_id=departement_id)
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    qs = (
        _base_investissement_queryset()
        .filter(departement_actuel_id=departement_id)
        .order_by("code_inventaire")
    )

    if statut is not None:
        return qs.filter(statut=statut)

    results = list(qs)
    cache.set(cache_key, results, timeout=TTL_DEPT_ASSETS)
    return results


def get_investissement_by_id(
    *, investissement_id: int
) -> Investissement | None:
    """Retourne un investissement par son identifiant avec ses relations préchargées."""
    return _base_investissement_queryset().filter(pk=investissement_id).first()


def get_investissement_by_numero_serie(
    *, numero_serie: str
) -> Investissement | None:
    """Recherche instantanée d'un investissement par son numéro de série."""
    return (
        _base_investissement_queryset()
        .filter(numero_serie=numero_serie)
        .first()
    )


def get_investissement_by_code_inventaire(
    *, code_inventaire: str
) -> Investissement | None:
    """Recherche instantanée d'un investissement par son code inventaire."""
    return (
        _base_investissement_queryset()
        .filter(code_inventaire=code_inventaire)
        .first()
    )



def _base_consommable_queryset() -> QuerySet[Consommable]:
    """QuerySet de base avec jointure sur le type de consommable."""
    return Consommable.objects.select_related("type_consommable")


def list_consommables(
    *,
    user=None,
    statut: str | None = None,
    type_consommable_id: int | None = None,
    search: str | None = None,
) -> QuerySet[Consommable]:
    """Liste les consommables traçables unitairement avec filtres optionnels.

    Le service IT voit toutes les pièces ; un autre département ne voit que les
    pièces qui lui ont été dotées (via l'attribution de dotation).
    """
    qs = _base_consommable_queryset().order_by("-created_at", "id")

    if user is not None and not getattr(
        getattr(user, "departement", None), "est_service_it", False
    ):
        departement_id = getattr(user, "departement_id", None)
        if departement_id is None:
            return qs.none()
        qs = qs.filter(
            attribution__dotation__dept_destinataire_id=departement_id
        )

    if statut:
        qs = qs.filter(statut=statut)
    if type_consommable_id is not None:
        qs = qs.filter(type_consommable_id=type_consommable_id)
    if search:
        qs = qs.filter(
            Q(code_barre_lot__icontains=search)
            | Q(type_consommable__designation__icontains=search)
            | Q(type_consommable__reference__icontains=search)
        )

    return qs


def get_consommable_by_id(*, consommable_id: int) -> Consommable | None:
    """Retourne un consommable physique par son identifiant."""
    return _base_consommable_queryset().filter(pk=consommable_id).first()


def get_consommable_by_code_barre(*, code_barre_lot: str) -> Consommable | None:
    """Recherche instantanée d'un consommable par son code-barres / lot."""
    return (
        _base_consommable_queryset()
        .filter(code_barre_lot=code_barre_lot)
        .first()
    )
