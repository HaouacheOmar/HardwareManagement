
from datetime import date

from django.core.cache import cache
from django.db.models import F, Prefetch, Q, QuerySet

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    HistoriqueStatutInvestissement,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.core.cache import CacheKeys
from apps.core.date_filters import filter_by_date_range

TTL_CATALOG_LIST = 15 * 60  # 15 minutes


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
        cached = cache.get(CacheKeys.TYPES_INVESTISSEMENT_LIST)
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
        cache.set(CacheKeys.TYPES_INVESTISSEMENT_LIST, results, timeout=TTL_CATALOG_LIST)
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
        cached = cache.get(CacheKeys.TYPES_CONSOMMABLE_LIST)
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
        cache.set(CacheKeys.TYPES_CONSOMMABLE_LIST, results, timeout=TTL_CATALOG_LIST)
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
    reseau: str | None = None,
    date_debut: date | None = None,
    date_fin: date | None = None,
) -> QuerySet[Investissement]:
    """Liste les équipements que l'utilisateur a le droit de voir.

    Le service IT voit tout le parc ; un autre département ne voit que ses
    équipements. ``reseau`` filtre sur l'installation réseau : ``installe``,
    ``snmp`` (supervision active) ou ``a_installer``.
    """
    qs = _base_investissement_queryset().order_by("-created_at", "code_inventaire")

    if not user.est_du_service_it:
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
            | Q(adresse_ip__icontains=search)
            | Q(type_investissement__designation__icontains=search)
            | Q(type_investissement__marque__icontains=search)
            | Q(type_investissement__reference__icontains=search)
            | Q(departement_actuel__nom_departement__icontains=search)
        )

    # Un équipement est « installé » dès qu'il a une adresse IP ou SNMP actif.
    installe = Q(adresse_ip__isnull=False) | Q(snmp_actif=True)
    if reseau == "installe":
        qs = qs.filter(installe)
    elif reseau == "snmp":
        qs = qs.filter(snmp_actif=True)
    elif reseau == "a_installer":
        qs = qs.exclude(installe)

    return filter_by_date_range(
        qs,
        "date_acquisition",
        date_debut,
        date_fin,
        datetime_field=False,
    )


def get_investissement_by_id(
    *, investissement_id: int
) -> Investissement | None:
    """Retourne un investissement par son identifiant avec ses relations préchargées."""
    return _base_investissement_queryset().filter(pk=investissement_id).first()


def get_historique_statuts(
    *, investissement_id: int
) -> QuerySet[HistoriqueStatutInvestissement]:
    """Changements de statut d'un équipement, du plus récent au plus ancien."""
    return HistoriqueStatutInvestissement.objects.filter(
        investissement_id=investissement_id
    ).select_related("employe")


def _base_consommable_queryset() -> QuerySet[Consommable]:
    """QuerySet de base avec jointure sur le type de consommable."""
    return Consommable.objects.select_related("type_consommable")


def _consommables_visibles(user) -> QuerySet[Consommable]:
    """Le service IT voit toutes les pièces, un département seulement les siennes."""
    qs = _base_consommable_queryset()
    if user is None or user.est_du_service_it:
        return qs
    return qs.filter(
        attributions__est_active=True,
        attributions__dotation__dept_destinataire_id=user.departement_id,
    )


def list_consommables(
    *,
    user=None,
    statut: str | None = None,
    type_consommable_id: int | None = None,
    search: str | None = None,
) -> QuerySet[Consommable]:
    """Liste les consommables traçables unitairement avec filtres optionnels.

    ``statut`` accepte plusieurs valeurs séparées par des virgules. ``search``
    trouve aussi une pièce sans code-barres par son numéro (« 12 » ou « #12 »).
    """
    qs = _consommables_visibles(user).order_by("-created_at", "id")

    if statut:
        qs = qs.filter(statut__in=statut.split(","))
    if type_consommable_id is not None:
        qs = qs.filter(type_consommable_id=type_consommable_id)
    if search:
        criteres = (
            Q(code_barre_lot__icontains=search)
            | Q(type_consommable__designation__icontains=search)
            | Q(type_consommable__reference__icontains=search)
        )
        numero = search.strip().removeprefix("#")
        # 9 chiffres au plus : au-delà, la base refuserait un nombre trop grand.
        if numero.isdecimal() and len(numero) <= 9:
            criteres |= Q(pk=int(numero))
        qs = qs.filter(criteres)

    return qs


def get_consommable_by_id(*, consommable_id: int, user=None) -> Consommable | None:
    """Retourne une pièce, ou ``None`` si ``user`` n'a pas le droit de la voir."""
    return _consommables_visibles(user).filter(pk=consommable_id).first()
