"""Contrôleurs REST des mouvements de stock (approvisionnements, dotations)."""

from __future__ import annotations

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.pagination import PaginatedResponseMixin
from apps.organization.permissions import (
    IsGestionnaireStockIT,
    IsITDepartment,
)

from . import selectors, services
from .serializers import (
    AffectationCreateSerializer,
    AffectationDetailSerializer,
    ApprovisionnementCreateSerializer,
    ApprovisionnementDetailSerializer,
    DotationCreateSerializer,
    DotationDetailSerializer,
)
from .tasks import generer_bon_affectation_pdf, generer_bon_dotation_pdf


def _get_or_404(instance, message: str):
    if instance is None:
        raise Http404(message)
    return instance


class ApprovisionnementListCreateAPIView(PaginatedResponseMixin, APIView):
    """Historique des entrées en stock et enregistrement d'un mouvement."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsGestionnaireStockIT()]
        return [IsAuthenticated(), IsITDepartment()]

    @extend_schema(
        summary="Lister les approvisionnements",
        responses={200: ApprovisionnementDetailSerializer(many=True)},
        tags=["Mouvements - Approvisionnements"],
    )
    def get(self, request):
        queryset = selectors.get_approvisionnements_for_user(user=request.user)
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
        approvisionnement = _get_or_404(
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
            return [IsAuthenticated(), IsGestionnaireStockIT()]
        return [IsAuthenticated()]

    @extend_schema(
        summary="Lister les affectations d'investissements",
        responses={200: AffectationDetailSerializer(many=True)},
        tags=["Mouvements - Affectations"],
    )
    def get(self, request):
        queryset = selectors.get_affectations_for_user(user=request.user)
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
        affectation = _get_or_404(
            selectors.get_affectation_by_id(affectation_id=pk, user=request.user),
            "Affectation introuvable.",
        )
        return Response(AffectationDetailSerializer(affectation).data)


class AffectationBonPDFAPIView(APIView):
    """Déclenche la génération asynchrone du PDF d'un bon d'affectation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Générer le PDF d'un bon d'affectation",
        responses={202: None},
        tags=["Mouvements - Affectations"],
    )
    def get(self, request, pk: int):
        _get_or_404(
            selectors.get_affectation_by_id(affectation_id=pk, user=request.user),
            "Affectation introuvable.",
        )
        result = generer_bon_affectation_pdf.delay(pk)
        return Response(
            {
                "detail": "La génération du bon d'affectation est en cours.",
                "tache_id": str(result.id),
            },
            status=status.HTTP_202_ACCEPTED,
        )


class DotationListCreateAPIView(PaginatedResponseMixin, APIView):
    """Bons de dotation de consommables vers les départements."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsGestionnaireStockIT()]
        return [IsAuthenticated()]

    @extend_schema(
        summary="Lister les dotations de consommables",
        responses={200: DotationDetailSerializer(many=True)},
        tags=["Mouvements - Dotations"],
    )
    def get(self, request):
        queryset = selectors.get_dotations_for_user(user=request.user)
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
        dotation = _get_or_404(
            selectors.get_dotation_by_id(dotation_id=pk, user=request.user),
            "Dotation introuvable.",
        )
        return Response(DotationDetailSerializer(dotation).data)


class DotationBonPDFAPIView(APIView):
    """Déclenche la génération asynchrone du PDF d'un bon de dotation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Générer le PDF d'un bon de dotation",
        responses={202: None},
        tags=["Mouvements - Dotations"],
    )
    def get(self, request, pk: int):
        _get_or_404(
            selectors.get_dotation_by_id(dotation_id=pk, user=request.user),
            "Dotation introuvable.",
        )
        result = generer_bon_dotation_pdf.delay(pk)
        return Response(
            {
                "detail": "La génération du bon de dotation est en cours.",
                "tache_id": str(result.id),
            },
            status=status.HTTP_202_ACCEPTED,
        )
