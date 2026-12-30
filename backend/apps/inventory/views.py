"""Contrôleurs REST des mouvements de stock (approvisionnements, dotations)."""

from __future__ import annotations

from io import BytesIO

from django.http import FileResponse, Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api import DATE_RANGE_PARAMETERS, get_or_404, parse_int_param
from apps.core.date_filters import parse_date_range
from apps.core.pagination import PaginatedResponseMixin
from apps.organization.permissions import (
    CanManageStock,
    IsITDepartment,
)

from . import selectors, services
from .bons import Bon, generer_bon_affectation, generer_bon_dotation
from .serializers import (
    AffectationCreateSerializer,
    AffectationDetailSerializer,
    ApprovisionnementCreateSerializer,
    ApprovisionnementDetailSerializer,
    DotationCreateSerializer,
    DotationDetailSerializer,
)

DEPARTEMENT_PARAMETER = OpenApiParameter(
    name="departement_id",
    type=int,
    required=False,
    description="Filtre sur le département bénéficiaire (destinataire).",
)


def _bon_file_response(bon: Bon, *, base_filename: str) -> FileResponse:
    """Renvoie le bon en pièce jointe téléchargeable."""
    return FileResponse(
        BytesIO(bon.contenu),
        as_attachment=True,
        filename=f"{base_filename}.{bon.extension}",
        content_type=(
            "application/pdf"
            if bon.extension == "pdf"
            else "text/html; charset=utf-8"
        ),
    )


class ApprovisionnementListCreateAPIView(PaginatedResponseMixin, APIView):
    """Historique des entrées en stock et enregistrement d'un mouvement."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageStock()]
        return [IsAuthenticated(), IsITDepartment()]

    @extend_schema(
        summary="Lister les approvisionnements",
        parameters=DATE_RANGE_PARAMETERS,
        responses={200: ApprovisionnementDetailSerializer(many=True)},
        tags=["Mouvements - Approvisionnements"],
    )
    def get(self, request):
        date_debut, date_fin = parse_date_range(request.query_params)
        queryset = selectors.get_approvisionnements_for_user(
            user=request.user,
            date_debut=date_debut,
            date_fin=date_fin,
        )
        return self.paginated_response(queryset, ApprovisionnementDetailSerializer)

    @extend_schema(
        summary="Enregistrer un approvisionnement (stockage initial ou restockage)",
        request=ApprovisionnementCreateSerializer,
        responses={201: ApprovisionnementDetailSerializer},
        tags=["Mouvements - Approvisionnements"],
    )
    def post(self, request):
        serializer = ApprovisionnementCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        approvisionnement = services.enregistrer_approvisionnement(
            operateur_it=request.user,
            **serializer.validated_data,
        )
        output = ApprovisionnementDetailSerializer(approvisionnement)
        return Response(output.data, status=status.HTTP_201_CREATED)


class ApprovisionnementDetailAPIView(APIView):
    """Consultation d'un mouvement d'entrée en stock."""

    permission_classes = [IsAuthenticated, IsITDepartment]

    @extend_schema(
        summary="Consulter un approvisionnement",
        responses={200: ApprovisionnementDetailSerializer},
        tags=["Mouvements - Approvisionnements"],
    )
    def get(self, request, pk: int):
        approvisionnement = get_or_404(
            selectors.get_approvisionnement_by_id(
                approvisionnement_id=pk, user=request.user
            ),
            "Approvisionnement introuvable.",
        )
        return Response(ApprovisionnementDetailSerializer(approvisionnement).data)


class AffectationListCreateAPIView(PaginatedResponseMixin, APIView):
    """Bons d'affectation d'équipements vers les départements."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageStock()]
        return [IsAuthenticated()]

    @extend_schema(
        summary="Lister les affectations d'investissements",
        parameters=[*DATE_RANGE_PARAMETERS, DEPARTEMENT_PARAMETER],
        responses={200: AffectationDetailSerializer(many=True)},
        tags=["Mouvements - Affectations"],
    )
    def get(self, request):
        date_debut, date_fin = parse_date_range(request.query_params)
        queryset = selectors.get_affectations_for_user(
            user=request.user,
            date_debut=date_debut,
            date_fin=date_fin,
            departement_id=parse_int_param(
                request.query_params.get("departement_id"),
                "departement_id",
            ),
        )
        return self.paginated_response(queryset, AffectationDetailSerializer)

    @extend_schema(
        summary="Créer un bon d'affectation d'investissements",
        request=AffectationCreateSerializer,
        responses={201: AffectationDetailSerializer},
        tags=["Mouvements - Affectations"],
    )
    def post(self, request):
        serializer = AffectationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        affectation = services.creer_affectation(
            operateur_it=request.user,
            **serializer.validated_data,
        )
        affectation = get_or_404(
            selectors.get_affectation_by_id(
                affectation_id=affectation.pk,
                user=request.user,
            ),
            "Affectation introuvable.",
        )
        output = AffectationDetailSerializer(affectation)
        return Response(output.data, status=status.HTTP_201_CREATED)


class AffectationDetailAPIView(APIView):
    """Consultation d'un bon d'affectation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consulter une affectation",
        responses={200: AffectationDetailSerializer},
        tags=["Mouvements - Affectations"],
    )
    def get(self, request, pk: int):
        affectation = get_or_404(
            selectors.get_affectation_by_id(affectation_id=pk, user=request.user),
            "Affectation introuvable.",
        )
        return Response(AffectationDetailSerializer(affectation).data)


class AffectationBonPDFAPIView(APIView):
    """Génère et télécharge le PDF d'un bon d'affectation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Télécharger le PDF d'un bon d'affectation",
        responses={200: bytes},
        tags=["Mouvements - Affectations"],
    )
    def get(self, request, pk: int):
        if not selectors.affectation_exists_for_user(
            affectation_id=pk,
            user=request.user,
        ):
            raise Http404("Affectation introuvable.")
        return _bon_file_response(
            generer_bon_affectation(pk),
            base_filename=f"bon-affectation-{pk}",
        )


class DotationListCreateAPIView(PaginatedResponseMixin, APIView):
    """Bons de dotation de consommables vers les départements."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), CanManageStock()]
        return [IsAuthenticated()]

    @extend_schema(
        summary="Lister les dotations de consommables",
        parameters=[*DATE_RANGE_PARAMETERS, DEPARTEMENT_PARAMETER],
        responses={200: DotationDetailSerializer(many=True)},
        tags=["Mouvements - Dotations"],
    )
    def get(self, request):
        date_debut, date_fin = parse_date_range(request.query_params)
        queryset = selectors.get_dotations_for_user(
            user=request.user,
            date_debut=date_debut,
            date_fin=date_fin,
            departement_id=parse_int_param(
                request.query_params.get("departement_id"),
                "departement_id",
            ),
        )
        return self.paginated_response(queryset, DotationDetailSerializer)

    @extend_schema(
        summary="Enregistrer une nouvelle dotation de consommables",
        request=DotationCreateSerializer,
        responses={201: DotationDetailSerializer},
        tags=["Mouvements - Dotations"],
    )
    def post(self, request):
        serializer = DotationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        dotation = services.creer_dotation(
            operateur_it=request.user,
            **serializer.validated_data,
        )
        dotation = get_or_404(
            selectors.get_dotation_by_id(
                dotation_id=dotation.pk,
                user=request.user,
            ),
            "Dotation introuvable.",
        )
        output = DotationDetailSerializer(dotation)
        return Response(output.data, status=status.HTTP_201_CREATED)


class DotationDetailAPIView(APIView):
    """Consultation d'un bon de dotation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consulter une dotation",
        responses={200: DotationDetailSerializer},
        tags=["Mouvements - Dotations"],
    )
    def get(self, request, pk: int):
        dotation = get_or_404(
            selectors.get_dotation_by_id(dotation_id=pk, user=request.user),
            "Dotation introuvable.",
        )
        return Response(DotationDetailSerializer(dotation).data)


class DotationBonPDFAPIView(APIView):
    """Génère et télécharge le PDF d'un bon de dotation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Télécharger le PDF d'un bon de dotation",
        responses={200: bytes},
        tags=["Mouvements - Dotations"],
    )
    def get(self, request, pk: int):
        if not selectors.dotation_exists_for_user(
            dotation_id=pk,
            user=request.user,
        ):
            raise Http404("Dotation introuvable.")
        return _bon_file_response(
            generer_bon_dotation(pk),
            base_filename=f"bon-dotation-{pk}",
        )
