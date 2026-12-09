from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog import selectors, services
from apps.catalog.serializers import (
    CodeInventaireSerializer,
    CompatibiliteSerializer,
    ConsommableChangeStatutSerializer,
    ConsommableCreateUpdateSerializer,
    ConsommableDetailSerializer,
    InvestissementChangeStatutSerializer,
    InvestissementCreateUpdateSerializer,
    InvestissementDetailSerializer,
    TypeConsommableSerializer,
    TypeInvestissementCompatibiliteWriteSerializer,
    TypeInvestissementDetailSerializer,
    TypeInvestissementSerializer,
)
from apps.core.date_filters import parse_date_range
from apps.organization.models import Role


class IsCatalogWriteAllowed(BasePermission):
    """Autorise les opérations d'écriture aux administrateurs IT et gestionnaires de stock."""

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        return bool(
            getattr(user, "is_superuser", False)
            or getattr(user, "role", None)
            in (Role.ADMIN_IT, Role.GESTIONNAIRE_STOCK)
        )


def _parse_bool_param(value: str | None) -> bool | None:
    """Convertit un paramètre de requête booléen ('true'/'false') en booléen Python."""
    if value is None or value == "":
        return None
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes", "oui"):
        return True
    if normalized in ("false", "0", "no", "non"):
        return False
    raise DRFValidationError({"detail": f"Valeur booléenne invalide : '{value}'."})


def _parse_int_param(value: str | None, param_name: str) -> int | None:
    """Convertit un paramètre de requête entier en int Python."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise DRFValidationError(
            {param_name: f"Le paramètre '{param_name}' doit être un entier valide."}
        ) from exc


def _get_or_404(instance, message: str):
    """Lève Http404 si l'objet retourné par un selector est None."""
    if instance is None:
        raise Http404(message)
    return instance


def _call_service(func, *args, **kwargs):
    """Exécute un service métier et convertit les ValidationError Django en erreurs DRF 400."""
    try:
        return func(*args, **kwargs)
    except DjangoValidationError as exc:
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise DRFValidationError(detail) from exc


def _is_service_it_user(user) -> bool:
    """Indique si l'utilisateur appartient au service IT ou possède les droits d'administration."""
    return bool(
        getattr(user, "is_superuser", False)
        or getattr(getattr(user, "departement", None), "est_service_it", False)
    )



class TypeInvestissementListCreateAPIView(APIView):
    """Liste et création des fiches catalogue de types d'investissement."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Lister les types d'investissement",
        parameters=[
            OpenApiParameter(name="categorie", type=str, required=False),
            OpenApiParameter(name="marque", type=str, required=False),
            OpenApiParameter(name="en_alerte", type=bool, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: TypeInvestissementSerializer(many=True)},
        tags=["Catalogue - Types d'investissement"],
    )
    def get(self, request):
        types_inv = selectors.list_types_investissement(
            categorie=request.query_params.get("categorie"),
            marque=request.query_params.get("marque"),
            en_alerte=_parse_bool_param(request.query_params.get("en_alerte")),
            search=request.query_params.get("search"),
        )
        serializer = TypeInvestissementSerializer(types_inv, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Créer un type d'investissement",
        request=TypeInvestissementSerializer,
        responses={201: TypeInvestissementSerializer},
        tags=["Catalogue - Types d'investissement"],
    )
    def post(self, request):
        serializer = TypeInvestissementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        type_inv = _call_service(
            services.create_type_investissement,
            **serializer.validated_data,
        )
        output = TypeInvestissementSerializer(type_inv)
        return Response(output.data, status=status.HTTP_201_CREATED)


class TypeInvestissementDetailAPIView(APIView):
    """Consultation et mise à jour d'un type d'investissement."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Détail d'un type d'investissement",
        responses={200: TypeInvestissementDetailSerializer},
        tags=["Catalogue - Types d'investissement"],
    )
    def get(self, request, pk: int):
        type_inv = _get_or_404(
            selectors.get_type_investissement_by_id(type_investissement_id=pk),
            "Type d'investissement introuvable.",
        )
        serializer = TypeInvestissementDetailSerializer(type_inv)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Mettre à jour un type d'investissement",
        request=TypeInvestissementSerializer,
        responses={200: TypeInvestissementDetailSerializer},
        tags=["Catalogue - Types d'investissement"],
    )
    def put(self, request, pk: int):
        return self._update(request, pk, partial=False)

    @extend_schema(
        summary="Mettre à jour partiellement un type d'investissement",
        request=TypeInvestissementSerializer,
        responses={200: TypeInvestissementDetailSerializer},
        tags=["Catalogue - Types d'investissement"],
    )
    def patch(self, request, pk: int):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk: int, *, partial: bool):
        type_inv = _get_or_404(
            selectors.get_type_investissement_by_id(type_investissement_id=pk),
            "Type d'investissement introuvable.",
        )
        serializer = TypeInvestissementSerializer(
            type_inv, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)

        updated = _call_service(
            services.update_type_investissement,
            type_investissement=type_inv,
            **serializer.validated_data,
        )
        refreshed = selectors.get_type_investissement_by_id(
            type_investissement_id=updated.pk
        )
        output = TypeInvestissementDetailSerializer(refreshed or updated)
        return Response(output.data, status=status.HTTP_200_OK)


class TypeInvestissementCompatibiliteAPIView(APIView):
    """Consultation et remplacement de la matrice de compatibilité d'un type d'investissement."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Lister les consommables compatibles d'un type d'investissement",
        responses={200: CompatibiliteSerializer(many=True)},
        tags=["Catalogue - Compatibilités"],
    )
    def get(self, request, pk: int):
        _get_or_404(
            selectors.get_type_investissement_by_id(type_investissement_id=pk),
            "Type d'investissement introuvable.",
        )
        compatibilites = selectors.list_compatibilites_for_type_investissement(
            type_investissement_id=pk
        )
        serializer = CompatibiliteSerializer(compatibilites, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Définir les consommables compatibles d'un type d'investissement",
        request=TypeInvestissementCompatibiliteWriteSerializer,
        responses={200: CompatibiliteSerializer(many=True)},
        tags=["Catalogue - Compatibilités"],
    )
    def put(self, request, pk: int):
        type_inv = _get_or_404(
            selectors.get_type_investissement_by_id(type_investissement_id=pk),
            "Type d'investissement introuvable.",
        )
        serializer = TypeInvestissementCompatibiliteWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        compatibilites = _call_service(
            services.set_type_investissement_compatibilites,
            type_investissement=type_inv,
            type_consommables=serializer.validated_data["type_consommable_ids"],
        )
        output = CompatibiliteSerializer(compatibilites, many=True)
        return Response(output.data, status=status.HTTP_200_OK)




class InvestissementListCreateAPIView(APIView):
    """Liste scopée par département et création d'équipements physiques."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Lister les investissements physiques",
        parameters=[
            OpenApiParameter(name="statut", type=str, required=False),
            OpenApiParameter(name="type_investissement_id", type=int, required=False),
            OpenApiParameter(name="departement_id", type=int, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="date_debut", type=str, required=False),
            OpenApiParameter(name="date_fin", type=str, required=False),
        ],
        responses={200: InvestissementDetailSerializer(many=True)},
        tags=["Catalogue - Investissements"],
    )
    def get(self, request):
        date_debut, date_fin = parse_date_range(request.query_params)
        investissements = selectors.list_investissements_for_user(
            user=request.user,
            statut=request.query_params.get("statut"),
            type_investissement_id=_parse_int_param(
                request.query_params.get("type_investissement_id"),
                "type_investissement_id",
            ),
            departement_id=_parse_int_param(
                request.query_params.get("departement_id"),
                "departement_id",
            ),
            search=request.query_params.get("search"),
            date_debut=date_debut,
            date_fin=date_fin,
        )
        serializer = InvestissementDetailSerializer(investissements, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Enregistrer un nouvel investissement physique",
        request=InvestissementCreateUpdateSerializer,
        responses={201: InvestissementDetailSerializer},
        tags=["Catalogue - Investissements"],
    )
    def post(self, request):
        serializer = InvestissementCreateUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        investissement = _call_service(
            services.create_investissement,
            **serializer.validated_data,
        )
        refreshed = selectors.get_investissement_by_id(
            investissement_id=investissement.pk
        )
        output = InvestissementDetailSerializer(refreshed or investissement)
        return Response(output.data, status=status.HTTP_201_CREATED)


class InvestissementNextCodeAPIView(APIView):
    """Propose le prochain code d'inventaire pour un modèle et une année."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        summary="Générer le prochain code d'inventaire",
        parameters=[
            OpenApiParameter(
                name="type_investissement_id", type=int, required=True
            ),
            OpenApiParameter(name="date_acquisition", type=str, required=False),
            OpenApiParameter(
                name="quantite",
                type=int,
                required=False,
                description="Nombre de codes consécutifs à proposer (1 à 100).",
            ),
        ],
        responses={200: CodeInventaireSerializer},
        tags=["Catalogue - Investissements"],
    )
    def get(self, request):
        type_id = _parse_int_param(
            request.query_params.get("type_investissement_id"),
            "type_investissement_id",
        )
        if type_id is None:
            raise DRFValidationError(
                {
                    "type_investissement_id": (
                        "Le paramètre 'type_investissement_id' est obligatoire."
                    )
                }
            )
        type_inv = _get_or_404(
            selectors.get_type_investissement_by_id(
                type_investissement_id=type_id
            ),
            "Modèle introuvable.",
        )

        date_acquisition = None
        raw_date = request.query_params.get("date_acquisition")
        if raw_date:
            date_acquisition = parse_date(raw_date)
            if date_acquisition is None:
                raise DRFValidationError(
                    {
                        "date_acquisition": (
                            "La date doit être au format AAAA-MM-JJ."
                        )
                    }
                )

        raw_quantite = _parse_int_param(
            request.query_params.get("quantite"), "quantite"
        )
        quantite = 1 if raw_quantite is None else raw_quantite
        if quantite < 1 or quantite > 100:
            raise DRFValidationError(
                {"quantite": "La quantité doit être comprise entre 1 et 100."}
            )

        codes = services.generate_codes_inventaire(
            type_investissement=type_inv,
            date_acquisition=date_acquisition,
            quantite=quantite,
        )
        return Response(
            {"code_inventaire": codes[0], "codes": codes},
            status=status.HTTP_200_OK,
        )


class InvestissementDetailAPIView(APIView):
    """Consultation et mise à jour d'un investissement physique."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Détail d'un investissement physique",
        responses={200: InvestissementDetailSerializer},
        tags=["Catalogue - Investissements"],
    )
    def get(self, request, pk: int):
        investissement = _get_or_404(
            selectors.get_investissement_by_id(investissement_id=pk),
            "Investissement introuvable.",
        )
        if (
            not _is_service_it_user(request.user)
            and investissement.departement_actuel_id != request.user.departement_id
        ):
            raise PermissionDenied(
                "Vous n'avez pas accès aux équipements d'un autre département."
            )
        serializer = InvestissementDetailSerializer(investissement)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Mettre à jour un investissement physique",
        request=InvestissementCreateUpdateSerializer,
        responses={200: InvestissementDetailSerializer},
        tags=["Catalogue - Investissements"],
    )
    def put(self, request, pk: int):
        return self._update(request, pk, partial=False)

    @extend_schema(
        summary="Mettre à jour partiellement un investissement physique",
        request=InvestissementCreateUpdateSerializer,
        responses={200: InvestissementDetailSerializer},
        tags=["Catalogue - Investissements"],
    )
    def patch(self, request, pk: int):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk: int, *, partial: bool):
        investissement = _get_or_404(
            selectors.get_investissement_by_id(investissement_id=pk),
            "Investissement introuvable.",
        )
        serializer = InvestissementCreateUpdateSerializer(
            investissement, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)

        updated = _call_service(
            services.update_investissement,
            investissement=investissement,
            **serializer.validated_data,
        )
        refreshed = selectors.get_investissement_by_id(investissement_id=updated.pk)
        output = InvestissementDetailSerializer(refreshed or updated)
        return Response(output.data, status=status.HTTP_200_OK)


class InvestissementChangeStatutAPIView(APIView):
    """Transition d'état stricte d'un investissement physique."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Changer le statut d'un investissement physique",
        request=InvestissementChangeStatutSerializer,
        responses={200: InvestissementDetailSerializer},
        tags=["Catalogue - Investissements"],
    )
    def post(self, request, pk: int):
        investissement = _get_or_404(
            selectors.get_investissement_by_id(investissement_id=pk),
            "Investissement introuvable.",
        )
        serializer = InvestissementChangeStatutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        updated = _call_service(
            services.change_investissement_statut,
            investissement=investissement,
            new_statut=serializer.validated_data["statut"],
        )
        refreshed = selectors.get_investissement_by_id(investissement_id=updated.pk)
        output = InvestissementDetailSerializer(refreshed or updated)
        return Response(output.data, status=status.HTTP_200_OK)




class TypeConsommableListCreateAPIView(APIView):
    """Liste et création des fiches catalogue de types de consommable."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Lister les types de consommable",
        parameters=[
            OpenApiParameter(name="categorie", type=str, required=False),
            OpenApiParameter(
                name="est_tracable_unitairement", type=bool, required=False
            ),
            OpenApiParameter(name="en_alerte", type=bool, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: TypeConsommableSerializer(many=True)},
        tags=["Catalogue - Types de consommable"],
    )
    def get(self, request):
        types_cons = selectors.list_types_consommable(
            categorie=request.query_params.get("categorie"),
            est_tracable_unitairement=_parse_bool_param(
                request.query_params.get("est_tracable_unitairement")
            ),
            en_alerte=_parse_bool_param(request.query_params.get("en_alerte")),
            search=request.query_params.get("search"),
        )
        serializer = TypeConsommableSerializer(types_cons, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Créer un type de consommable",
        request=TypeConsommableSerializer,
        responses={201: TypeConsommableSerializer},
        tags=["Catalogue - Types de consommable"],
    )
    def post(self, request):
        serializer = TypeConsommableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        type_cons = _call_service(
            services.create_type_consommable,
            **serializer.validated_data,
        )
        output = TypeConsommableSerializer(type_cons)
        return Response(output.data, status=status.HTTP_201_CREATED)


class TypeConsommableDetailAPIView(APIView):
    """Consultation et mise à jour d'un type de consommable."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Détail d'un type de consommable",
        responses={200: TypeConsommableSerializer},
        tags=["Catalogue - Types de consommable"],
    )
    def get(self, request, pk: int):
        type_cons = _get_or_404(
            selectors.get_type_consommable_by_id(type_consommable_id=pk),
            "Type de consommable introuvable.",
        )
        serializer = TypeConsommableSerializer(type_cons)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Mettre à jour un type de consommable",
        request=TypeConsommableSerializer,
        responses={200: TypeConsommableSerializer},
        tags=["Catalogue - Types de consommable"],
    )
    def put(self, request, pk: int):
        return self._update(request, pk, partial=False)

    @extend_schema(
        summary="Mettre à jour partiellement un type de consommable",
        request=TypeConsommableSerializer,
        responses={200: TypeConsommableSerializer},
        tags=["Catalogue - Types de consommable"],
    )
    def patch(self, request, pk: int):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk: int, *, partial: bool):
        type_cons = _get_or_404(
            selectors.get_type_consommable_by_id(type_consommable_id=pk),
            "Type de consommable introuvable.",
        )
        serializer = TypeConsommableSerializer(
            type_cons, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)

        updated = _call_service(
            services.update_type_consommable,
            type_consommable=type_cons,
            **serializer.validated_data,
        )
        output = TypeConsommableSerializer(updated)
        return Response(output.data, status=status.HTTP_200_OK)



class ConsommableListCreateAPIView(APIView):
    """Liste et création des consommables physiques traçables unitairement."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Lister les consommables physiques",
        parameters=[
            OpenApiParameter(name="statut", type=str, required=False),
            OpenApiParameter(name="type_consommable_id", type=int, required=False),
            OpenApiParameter(name="search", type=str, required=False),
        ],
        responses={200: ConsommableDetailSerializer(many=True)},
        tags=["Catalogue - Consommables"],
    )
    def get(self, request):
        consommables = selectors.list_consommables(
            user=request.user,
            statut=request.query_params.get("statut"),
            type_consommable_id=_parse_int_param(
                request.query_params.get("type_consommable_id"),
                "type_consommable_id",
            ),
            search=request.query_params.get("search"),
        )
        serializer = ConsommableDetailSerializer(consommables, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Enregistrer un nouveau consommable physique",
        request=ConsommableCreateUpdateSerializer,
        responses={201: ConsommableDetailSerializer},
        tags=["Catalogue - Consommables"],
    )
    def post(self, request):
        serializer = ConsommableCreateUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        consommable = _call_service(
            services.create_consommable,
            **serializer.validated_data,
        )
        refreshed = selectors.get_consommable_by_id(consommable_id=consommable.pk)
        output = ConsommableDetailSerializer(refreshed or consommable)
        return Response(output.data, status=status.HTTP_201_CREATED)


class ConsommableDetailAPIView(APIView):
    """Consultation et mise à jour d'un consommable physique."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Détail d'un consommable physique",
        responses={200: ConsommableDetailSerializer},
        tags=["Catalogue - Consommables"],
    )
    def get(self, request, pk: int):
        consommable = _get_or_404(
            selectors.get_consommable_by_id(consommable_id=pk),
            "Consommable introuvable.",
        )
        serializer = ConsommableDetailSerializer(consommable)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Mettre à jour un consommable physique",
        request=ConsommableCreateUpdateSerializer,
        responses={200: ConsommableDetailSerializer},
        tags=["Catalogue - Consommables"],
    )
    def put(self, request, pk: int):
        return self._update(request, pk, partial=False)

    @extend_schema(
        summary="Mettre à jour partiellement un consommable physique",
        request=ConsommableCreateUpdateSerializer,
        responses={200: ConsommableDetailSerializer},
        tags=["Catalogue - Consommables"],
    )
    def patch(self, request, pk: int):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk: int, *, partial: bool):
        consommable = _get_or_404(
            selectors.get_consommable_by_id(consommable_id=pk),
            "Consommable introuvable.",
        )
        serializer = ConsommableCreateUpdateSerializer(
            consommable, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)

        validated = dict(serializer.validated_data)
        validated.pop("type_consommable", None)

        updated = _call_service(
            services.update_consommable,
            consommable=consommable,
            **validated,
        )
        refreshed = selectors.get_consommable_by_id(consommable_id=updated.pk)
        output = ConsommableDetailSerializer(refreshed or updated)
        return Response(output.data, status=status.HTTP_200_OK)


class ConsommableChangeStatutAPIView(APIView):
    """Transition d'état stricte d'un consommable physique."""

    permission_classes = (IsAuthenticated, IsCatalogWriteAllowed)

    @extend_schema(
        summary="Changer le statut d'un consommable physique",
        request=ConsommableChangeStatutSerializer,
        responses={200: ConsommableDetailSerializer},
        tags=["Catalogue - Consommables"],
    )
    def post(self, request, pk: int):
        consommable = _get_or_404(
            selectors.get_consommable_by_id(consommable_id=pk),
            "Consommable introuvable.",
        )
        serializer = ConsommableChangeStatutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        updated = _call_service(
            services.change_consommable_statut,
            consommable=consommable,
            new_statut=serializer.validated_data["statut"],
        )
        refreshed = selectors.get_consommable_by_id(consommable_id=updated.pk)
        output = ConsommableDetailSerializer(refreshed or updated)
        return Response(output.data, status=status.HTTP_200_OK)
