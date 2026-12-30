"""Contrôleurs REST du suivi d'exploitation et de l'audit des retours."""

from __future__ import annotations

from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Investissement
from apps.catalog.serializers import InvestissementDetailSerializer
from apps.core.date_filters import parse_date_range
from apps.core.pagination import PaginatedResponseMixin
from apps.organization.permissions import (
    CanManageStockOrSuivi,
    CanManageSuivi,
    IsActiveEmploye,
    IsSnmpMismatchHandler,
)
from apps.organization.serializers import MessageSerializer
from apps.tracking.models import NotificationAlerte

from . import selectors, services
from .serializers import (
    ChangerAdresseIpSnmpSerializer,
    CorrigerFicheSnmpSerializer,
    InstallationConsommableCreateSerializer,
    InstallationConsommableDetailSerializer,
    InstallerEquipementSerializer,
    LectureSNMPDetailSerializer,
    LireCompteurSNMPSerializer,
    NotificationAlerteSerializer,
    ReleveCompteurCreateSerializer,
    ReleveCompteurDetailSerializer,
    ResultatTestSNMPSerializer,
    RetirerConsommableSerializer,
    RetourConsommableCreateSerializer,
    RetourConsommableDetailSerializer,
    RetourDiagnosticSerializer,
    TesterConnexionSNMPSerializer,
)

DATE_RANGE_PARAMETERS = [
    OpenApiParameter(
        name="date_debut",
        type=str,
        required=False,
        description="Borne inférieure inclusive (AAAA-MM-JJ).",
    ),
    OpenApiParameter(
        name="date_fin",
        type=str,
        required=False,
        description="Borne supérieure inclusive (AAAA-MM-JJ).",
    ),
]


def _get_or_404(instance, message: str):
    if instance is None:
        raise Http404(message)
    return instance


class _ReadOrActiveEmployePermissionsMixin:
    """Lecture pour tout employé authentifié, écriture pour un compte actif."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsActiveEmploye()]
        return [IsAuthenticated()]


class InstallationConsommableListCreateAPIView(
    PaginatedResponseMixin, _ReadOrActiveEmployePermissionsMixin, APIView
):
    """Historique des installations et pose d'un consommable."""

    @extend_schema(
        summary="Lister les installations de consommables",
        parameters=DATE_RANGE_PARAMETERS,
        responses={200: InstallationConsommableDetailSerializer(many=True)},
        tags=["Suivi - Installations"],
    )
    def get(self, request):
        actives_only = request.query_params.get("actives") in ("1", "true", "oui")
        date_debut, date_fin = parse_date_range(request.query_params)
        queryset = selectors.get_installations_for_user(
            user=request.user,
            actives_only=actives_only,
            date_debut=date_debut,
            date_fin=date_fin,
        )
        return self.paginated_response(
            queryset, InstallationConsommableDetailSerializer
        )

    @extend_schema(
        summary="Installer un consommable sur un équipement",
        request=InstallationConsommableCreateSerializer,
        responses={201: InstallationConsommableDetailSerializer},
        tags=["Suivi - Installations"],
    )
    def post(self, request):
        serializer = InstallationConsommableCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        installation = services.installer_consommable(
            operateur_it=request.user,
            **serializer.validated_data,
        )
        output = InstallationConsommableDetailSerializer(installation)
        return Response(output.data, status=status.HTTP_201_CREATED)


class InstallationConsommableDetailAPIView(APIView):
    """Consultation d'une installation."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consulter une installation de consommable",
        responses={200: InstallationConsommableDetailSerializer},
        tags=["Suivi - Installations"],
    )
    def get(self, request, pk: int):
        installation = _get_or_404(
            selectors.get_installation_by_id(installation_id=pk, user=request.user),
            "Installation introuvable.",
        )
        return Response(InstallationConsommableDetailSerializer(installation).data)


class RetirerConsommableAPIView(APIView):
    """Clôture une installation et retire le consommable de l'équipement."""

    permission_classes = [IsAuthenticated, CanManageStockOrSuivi]

    @extend_schema(
        summary="Retirer un consommable installé",
        request=RetirerConsommableSerializer,
        responses={200: InstallationConsommableDetailSerializer},
        tags=["Suivi - Installations"],
    )
    def post(self, request, pk: int):
        installation = _get_or_404(
            selectors.get_installation_by_id(installation_id=pk, user=request.user),
            "Installation introuvable.",
        )
        serializer = RetirerConsommableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        installation = services.retirer_consommable(
            operateur_it=request.user,
            installation=installation,
            **serializer.validated_data,
        )
        output = InstallationConsommableDetailSerializer(installation)
        return Response(output.data, status=status.HTTP_200_OK)


class InstallerEquipementAPIView(APIView):
    """Installe un équipement en configurant son adresse IP et sa supervision SNMP."""

    permission_classes = [IsAuthenticated, IsActiveEmploye]

    @extend_schema(
        summary="Installer un équipement et configurer sa supervision SNMP",
        request=InstallerEquipementSerializer,
        responses={200: InvestissementDetailSerializer},
        tags=["Suivi - Installations"],
    )
    def post(self, request):
        serializer = InstallerEquipementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        investissement = services.installer_equipement(
            operateur_it=request.user,
            investissement=validated["investissement"],
            adresse_ip=validated.get("adresse_ip"),
            snmp_actif=validated.get("snmp_actif", True),
            snmp_port=validated.get("snmp_port"),
            snmp_version=validated.get("snmp_version"),
            snmp_community=validated.get("snmp_community", ""),
            snmp_oid_compteur=validated.get("snmp_oid_compteur"),
        )
        return Response(
            InvestissementDetailSerializer(investissement).data,
            status=status.HTTP_200_OK,
        )


class TesterConnexionSNMPAPIView(APIView):
    """Teste la communication SNMP d'un équipement lors de son installation."""

    permission_classes = [IsAuthenticated, IsActiveEmploye]

    @extend_schema(
        summary="Tester la connexion SNMP d'un équipement",
        request=TesterConnexionSNMPSerializer,
        responses={200: ResultatTestSNMPSerializer},
        tags=["Suivi - Installations"],
    )
    def post(self, request):
        serializer = TesterConnexionSNMPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        kwargs = {
            "operateur": request.user,
            "investissement": validated["investissement"],
            "snmp_port": validated.get("snmp_port"),
            "snmp_version": validated.get("snmp_version"),
            "snmp_community": validated.get("snmp_community", ""),
            "snmp_oid_compteur": validated.get("snmp_oid_compteur"),
        }
        if "adresse_ip" in validated:
            kwargs["adresse_ip"] = validated["adresse_ip"]

        resultat = services.tester_connexion_snmp(**kwargs)
        return Response(
            ResultatTestSNMPSerializer(resultat).data,
            status=status.HTTP_200_OK,
        )


class ReleveCompteurListCreateAPIView(
    PaginatedResponseMixin, _ReadOrActiveEmployePermissionsMixin, APIView
):
    """Historique des relevés de compteurs et saisie d'un relevé."""

    @extend_schema(
        summary="Lister les relevés de compteurs",
        parameters=DATE_RANGE_PARAMETERS,
        responses={200: ReleveCompteurDetailSerializer(many=True)},
        tags=["Suivi - Relevés"],
    )
    def get(self, request):
        date_debut, date_fin = parse_date_range(request.query_params)
        queryset = selectors.get_releves_for_user(
            user=request.user,
            date_debut=date_debut,
            date_fin=date_fin,
        )
        return self.paginated_response(queryset, ReleveCompteurDetailSerializer)

    @extend_schema(
        summary="Enregistrer un relevé périodique de compteur",
        request=ReleveCompteurCreateSerializer,
        responses={201: ReleveCompteurDetailSerializer},
        tags=["Suivi - Relevés"],
    )
    def post(self, request):
        serializer = ReleveCompteurCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        releve = services.enregistrer_releve_compteur(
            operateur_it=request.user,
            **serializer.validated_data,
        )
        output = ReleveCompteurDetailSerializer(releve)
        return Response(output.data, status=status.HTTP_201_CREATED)


class ReleveCompteurDetailAPIView(APIView):
    """Consultation d'un relevé de compteur."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consulter un relevé de compteur",
        responses={200: ReleveCompteurDetailSerializer},
        tags=["Suivi - Relevés"],
    )
    def get(self, request, pk: int):
        releve = _get_or_404(
            selectors.get_releve_by_id(releve_id=pk, user=request.user),
            "Relevé de compteur introuvable.",
        )
        return Response(ReleveCompteurDetailSerializer(releve).data)


class LectureSNMPListAPIView(APIView):
    """Consultation des lectures SNMP d'un équipement."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Dernière lecture SNMP réussie d'un équipement",
        parameters=[
            OpenApiParameter(
                name="investissement_id", type=int, required=True
            )
        ],
        responses={200: LectureSNMPDetailSerializer},
        tags=["Suivi - Relevés"],
    )
    def get(self, request):
        raw_id = request.query_params.get("investissement_id")
        try:
            investissement_id = int(raw_id) if raw_id else None
        except (TypeError, ValueError):
            investissement_id = None
        if investissement_id is None:
            return Response(
                {"investissement_id": "Le paramètre est obligatoire."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            lecture = services.derniere_lecture_snmp_pour_investissement_id(
                operateur=request.user,
                investissement_id=investissement_id,
            )
        except Investissement.DoesNotExist:
            raise Http404("Équipement introuvable.") from None
        return Response(
            {
                "lecture": (
                    LectureSNMPDetailSerializer(lecture).data
                    if lecture is not None
                    else None
                )
            }
        )


class LireCompteurSNMPAPIView(APIView):
    """Interroge une imprimante par SNMP et journalise la lecture."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Lire le compteur d'un équipement par SNMP",
        request=LireCompteurSNMPSerializer,
        responses={200: LectureSNMPDetailSerializer},
        tags=["Suivi - Relevés"],
    )
    def post(self, request):
        serializer = LireCompteurSNMPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lecture = services.lire_compteur_snmp(
            operateur=request.user,
            investissement=serializer.validated_data["investissement"],
        )
        return Response(LectureSNMPDetailSerializer(lecture).data)


class RetourConsommableListCreateAPIView(
    PaginatedResponseMixin, _ReadOrActiveEmployePermissionsMixin, APIView
):
    """Dossiers de retour de consommables et déclaration d'un retour."""

    @extend_schema(
        summary="Lister les retours de consommables",
        parameters=DATE_RANGE_PARAMETERS,
        responses={200: RetourConsommableDetailSerializer(many=True)},
        tags=["Suivi - Retours"],
    )
    def get(self, request):
        date_debut, date_fin = parse_date_range(request.query_params)
        queryset = selectors.get_retours_for_user(
            user=request.user,
            date_debut=date_debut,
            date_fin=date_fin,
        )
        return self.paginated_response(queryset, RetourConsommableDetailSerializer)

    @extend_schema(
        summary="Déclarer le retour d'un consommable",
        request=RetourConsommableCreateSerializer,
        responses={201: RetourConsommableDetailSerializer},
        tags=["Suivi - Retours"],
    )
    def post(self, request):
        serializer = RetourConsommableCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        retour = services.declarer_retour_consommable(
            declarant=request.user,
            **serializer.validated_data,
        )
        output = RetourConsommableDetailSerializer(retour)
        return Response(output.data, status=status.HTTP_201_CREATED)


class RetourConsommableDetailAPIView(APIView):
    """Consultation d'un dossier de retour."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Consulter un retour de consommable",
        responses={200: RetourConsommableDetailSerializer},
        tags=["Suivi - Retours"],
    )
    def get(self, request, pk: int):
        retour = _get_or_404(
            selectors.get_retour_by_id(retour_id=pk, user=request.user),
            "Retour de consommable introuvable.",
        )
        return Response(RetourConsommableDetailSerializer(retour).data)


class DiagnostiquerRetourAPIView(APIView):
    """Clôt l'audit technique d'un retour et enregistre le verdict IT."""

    permission_classes = [IsAuthenticated, CanManageSuivi]

    @extend_schema(
        summary="Diagnostiquer un retour de consommable",
        request=RetourDiagnosticSerializer,
        responses={200: RetourConsommableDetailSerializer},
        tags=["Suivi - Retours"],
    )
    def post(self, request, pk: int):
        retour = _get_or_404(
            selectors.get_retour_by_id(retour_id=pk, user=request.user),
            "Retour de consommable introuvable.",
        )
        serializer = RetourDiagnosticSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        retour = services.valider_diagnostic_retour(
            retour=retour,
            employe_it=request.user,
            **serializer.validated_data,
        )
        output = RetourConsommableDetailSerializer(retour)
        return Response(output.data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Alertes SNMP (cloche) et corrections de fiche / adresse IP
# ---------------------------------------------------------------------------


class NotificationAlerteListAPIView(PaginatedResponseMixin, APIView):
    """Liste des alertes persistées, réservée à ADMIN_IT et Opérateur IT."""

    permission_classes = [IsAuthenticated, IsSnmpMismatchHandler]

    @extend_schema(
        summary="Lister les notifications d'alerte SNMP",
        responses={200: NotificationAlerteSerializer(many=True)},
        tags=["Suivi - Notifications"],
    )
    def get(self, request):
        inclure_resolues = request.query_params.get("inclure_resolues") in (
            "1",
            "true",
            "oui",
        )
        queryset = NotificationAlerte.objects.select_related(
            "investissement", "investissement__type_investissement"
        )
        if not inclure_resolues:
            queryset = queryset.filter(est_resolue=False)
        queryset = queryset.order_by("-updated_at", "-id")
        return self.paginated_response(queryset, NotificationAlerteSerializer)


class NotificationAlerteMarquerLueAPIView(APIView):
    """Marque une alerte SNMP comme lue."""

    permission_classes = [IsAuthenticated, IsSnmpMismatchHandler]

    @extend_schema(
        summary="Marquer une notification SNMP comme lue",
        request=None,
        responses={200: NotificationAlerteSerializer},
        tags=["Suivi - Notifications"],
    )
    def post(self, request, pk: int):
        notification = _get_or_404(
            NotificationAlerte.objects.select_related(
                "investissement", "investissement__type_investissement"
            )
            .filter(pk=pk)
            .first(),
            "Notification introuvable.",
        )
        if not notification.est_lue:
            notification.est_lue = True
            notification.save(update_fields=["est_lue", "updated_at"])
        return Response(NotificationAlerteSerializer(notification).data)


class NotificationAlerteToutLireAPIView(APIView):
    """Marque toutes les alertes non lues comme lues."""

    permission_classes = [IsAuthenticated, IsSnmpMismatchHandler]

    @extend_schema(
        summary="Marquer toutes les notifications SNMP comme lues",
        request=None,
        responses={200: MessageSerializer},
        tags=["Suivi - Notifications"],
    )
    def post(self, request):
        NotificationAlerte.objects.filter(est_resolue=False, est_lue=False).update(
            est_lue=True
        )
        return Response({"detail": "Notifications marquées comme lues."})


class CorrigerFicheSnmpAPIView(APIView):
    """Applique la série lue à la fiche de l'équipement (action cloche)."""

    permission_classes = [IsAuthenticated, IsSnmpMismatchHandler]

    @extend_schema(
        summary="Corriger la fiche avec le numéro de série lu",
        request=CorrigerFicheSnmpSerializer,
        responses={200: InvestissementDetailSerializer},
        tags=["Suivi - Notifications"],
    )
    def post(self, request, pk: int):
        investissement = _get_or_404(
            Investissement.objects.filter(pk=pk).first(),
            "Équipement introuvable.",
        )
        serializer = CorrigerFicheSnmpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = services.corriger_fiche_snmp(
            operateur=request.user,
            investissement=investissement,
            numero_serie=serializer.validated_data.get("numero_serie"),
        )
        return Response(InvestissementDetailSerializer(updated).data)


class ChangerAdresseIpSnmpAPIView(APIView):
    """Change l'adresse IP SNMP de l'équipement (action cloche)."""

    permission_classes = [IsAuthenticated, IsSnmpMismatchHandler]

    @extend_schema(
        summary="Changer l'adresse IP SNMP",
        request=ChangerAdresseIpSnmpSerializer,
        responses={200: InvestissementDetailSerializer},
        tags=["Suivi - Notifications"],
    )
    def post(self, request, pk: int):
        investissement = _get_or_404(
            Investissement.objects.filter(pk=pk).first(),
            "Équipement introuvable.",
        )
        serializer = ChangerAdresseIpSnmpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = services.changer_adresse_ip_snmp(
            operateur=request.user,
            investissement=investissement,
            adresse_ip=serializer.validated_data["adresse_ip"],
        )
        return Response(InvestissementDetailSerializer(updated).data)
