
from __future__ import annotations

from django.conf import settings
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.authentication import blacklist_refresh_token, issue_tokens_for_user
from apps.core.cookies import clear_auth_cookies, set_auth_cookies
from apps.core.pagination import PaginatedResponseMixin

from . import selectors, services
from .models import Departement, Employe
from .permissions import IsAdminIT
from .serializers import (
    ChangePasswordSerializer,
    DepartementSerializer,
    EmployeProfileSerializer,
    EmployeWriteSerializer,
    LoginSerializer,
    MessageSerializer,
    ResetPasswordSerializer,
    ToggleActiveSerializer,
)


class LoginAPIView(APIView):
    """Authentifie un employé et dépose les JWT en cookies HttpOnly."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    @extend_schema(
        summary="Connexion utilisateur (cookies JWT HttpOnly)",
        request=LoginSerializer,
        responses={200: EmployeProfileSerializer},
        tags=["Authentification"],
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        employe = serializer.validated_data["user"]

        access_token, refresh_token = issue_tokens_for_user(employe)
        response = Response(EmployeProfileSerializer(employe).data, status=status.HTTP_200_OK)
        set_auth_cookies(
            response,
            access_token=access_token,
            refresh_token=refresh_token,
        )
        get_token(request)  # Dépose le cookie csrftoken lisible par React.
        return response


class RefreshTokenAPIView(APIView):
    """Renouvelle l'access token à partir du cookie de rafraîchissement."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_refresh"

    @extend_schema(
        summary="Renouvellement des JWT via cookie HttpOnly",
        request=None,
        responses={200: MessageSerializer},
        tags=["Authentification"],
    )
    def post(self, request):
        raw_refresh = request.COOKIES.get(settings.JWT_REFRESH_COOKIE)
        if not raw_refresh:
            return Response(
                {"detail": "Cookie de rafraîchissement absent.", "code": "refresh_cookie_absent"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            refresh = RefreshToken(raw_refresh)
        except TokenError:
            return Response(
                {"detail": "Session expirée ou invalide.", "code": "refresh_invalide"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        employe = (
            Employe.objects.select_related("departement")
            .filter(pk=refresh["user_id"], est_actif=True)
            .first()
        )
        if employe is None:
            return Response(
                {"detail": "Compte introuvable ou désactivé.", "code": "compte_indisponible"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        blacklist_refresh_token(raw_refresh)
        access_token, new_refresh = issue_tokens_for_user(employe)

        response = Response({"detail": "Token renouvelé."}, status=status.HTTP_200_OK)
        set_auth_cookies(
            response,
            access_token=access_token,
            refresh_token=new_refresh,
        )
        return response


class LogoutAPIView(APIView):
    """Blackliste le refresh token et supprime les cookies d'authentification.

    L'accès reste ouvert : la déconnexion doit aboutir même si le jeton
    d'accès est expiré ou déjà invalide, sinon le refresh token subsisterait
    et l'utilisateur serait reconnecté silencieusement à la visite suivante.
    """

    permission_classes = [AllowAny]

    @extend_schema(
        summary="Déconnexion et suppression des cookies",
        request=None,
        responses={200: MessageSerializer},
        tags=["Authentification"],
    )
    def post(self, request):
        raw_refresh = request.COOKIES.get(settings.JWT_REFRESH_COOKIE)
        if raw_refresh:
            blacklist_refresh_token(raw_refresh)

        response = Response({"detail": "Déconnexion réussie."}, status=status.HTTP_200_OK)
        clear_auth_cookies(response)
        return response


class CurrentEmployeAPIView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Profil de l'employé connecté",
        responses={200: EmployeProfileSerializer},
        tags=["Authentification"],
    )
    def get(self, request):
        return Response(EmployeProfileSerializer(request.user).data)


class ChangePasswordAPIView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "change_password"

    @extend_schema(
        summary="Modification de son propre mot de passe",
        request=ChangePasswordSerializer,
        responses={200: MessageSerializer},
        tags=["Authentification"],
    )
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.changer_mot_de_passe(
            request.user,
            ancien_mot_de_passe=serializer.validated_data["ancien_mot_de_passe"],
            nouveau_mot_de_passe=serializer.validated_data["nouveau_mot_de_passe"],
        )
        return Response({"detail": "Mot de passe modifié."}, status=status.HTTP_200_OK)




class DepartementListCreateAPIView(PaginatedResponseMixin, APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsAdminIT()]
        return [IsAuthenticated()]

    @extend_schema(
        summary="Lister les départements",
        responses={200: DepartementSerializer(many=True)},
        tags=["Organisation - Départements"],
    )
    def get(self, request):
        return self.paginated_response(selectors.list_departements(), DepartementSerializer)

    @extend_schema(
        summary="Créer un département (ADMIN_IT)",
        request=DepartementSerializer,
        responses={201: DepartementSerializer},
        tags=["Organisation - Départements"],
    )
    def post(self, request):
        serializer = DepartementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        departement = services.creer_departement(**serializer.validated_data)
        return Response(
            DepartementSerializer(departement).data,
            status=status.HTTP_201_CREATED,
        )


class DepartementDetailAPIView(APIView):
    def get_permissions(self):
        if self.request.method in ("PUT", "PATCH"):
            return [IsAuthenticated(), IsAdminIT()]
        return [IsAuthenticated()]

    def get_object(self, pk: int) -> Departement:
        return get_object_or_404(Departement, pk=pk)

    @extend_schema(
        summary="Consulter un département",
        responses={200: DepartementSerializer},
        tags=["Organisation - Départements"],
    )
    def get(self, request, pk):
        return Response(DepartementSerializer(self.get_object(pk)).data)

    @extend_schema(
        summary="Modifier un département (ADMIN_IT)",
        request=DepartementSerializer,
        responses={200: DepartementSerializer},
        tags=["Organisation - Départements"],
    )
    def put(self, request, pk):
        return self._update(request, pk, partial=False)

    @extend_schema(
        summary="Modifier partiellement un département (ADMIN_IT)",
        request=DepartementSerializer,
        responses={200: DepartementSerializer},
        tags=["Organisation - Départements"],
    )
    def patch(self, request, pk):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk, *, partial: bool):
        departement = self.get_object(pk)
        serializer = DepartementSerializer(
            departement,
            data=request.data,
            partial=partial,
        )
        serializer.is_valid(raise_exception=True)

        departement = services.modifier_departement(
            departement,
            **serializer.validated_data,
        )
        return Response(DepartementSerializer(departement).data)



class EmployeListCreateAPIView(PaginatedResponseMixin, APIView):
    permission_classes = [IsAuthenticated, IsAdminIT]

    @extend_schema(
        summary="Lister les comptes employés",
        responses={200: EmployeProfileSerializer(many=True)},
        tags=["Organisation - Employés"],
    )
    def get(self, request):
        search = request.query_params.get("search")
        return self.paginated_response(
            selectors.list_employes(search=search),
            EmployeProfileSerializer,
        )

    @extend_schema(
        summary="Créer un compte employé",
        request=EmployeWriteSerializer,
        responses={201: EmployeProfileSerializer},
        tags=["Organisation - Employés"],
    )
    def post(self, request):
        serializer = EmployeWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = dict(serializer.validated_data)
        password = data.pop("password")
        employe = services.creer_employe(password=password, **data)
        return Response(
            EmployeProfileSerializer(employe).data,
            status=status.HTTP_201_CREATED,
        )


class EmployeDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminIT]

    def get_object(self, pk: int) -> Employe:
        return get_object_or_404(
            Employe.objects.select_related("departement"),
            pk=pk,
        )

    @extend_schema(
        summary="Consulter un compte employé",
        responses={200: EmployeProfileSerializer},
        tags=["Organisation - Employés"],
    )
    def get(self, request, pk):
        return Response(EmployeProfileSerializer(self.get_object(pk)).data)

    @extend_schema(
        summary="Modifier un compte employé",
        request=EmployeWriteSerializer,
        responses={200: EmployeProfileSerializer},
        tags=["Organisation - Employés"],
    )
    def put(self, request, pk):
        return self._update(request, pk, partial=False)

    @extend_schema(
        summary="Modifier partiellement un compte employé",
        request=EmployeWriteSerializer,
        responses={200: EmployeProfileSerializer},
        tags=["Organisation - Employés"],
    )
    def patch(self, request, pk):
        return self._update(request, pk, partial=True)

    def _update(self, request, pk, *, partial: bool):
        employe = self.get_object(pk)
        serializer = EmployeWriteSerializer(employe, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        data = dict(serializer.validated_data)
        password = data.pop("password", None)

        if data:
            employe = services.modifier_employe(employe, **data)
        if password:
            employe = services.reinitialiser_mot_de_passe(
                employe,
                nouveau_mot_de_passe=password,
            )

        return Response(EmployeProfileSerializer(employe).data)


class EmployeToggleActiveAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminIT]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "toggle_active"

    @extend_schema(
        summary="Activer ou désactiver un compte employé",
        request=ToggleActiveSerializer,
        responses={200: EmployeProfileSerializer},
        tags=["Organisation - Employés"],
    )
    def post(self, request, pk):
        employe = get_object_or_404(Employe, pk=pk)
        serializer = ToggleActiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if serializer.validated_data["est_actif"]:
            employe = services.activer_employe(employe)
        else:
            employe = services.desactiver_employe(employe, acteur=request.user)

        return Response(EmployeProfileSerializer(employe).data)


class EmployeResetPasswordAPIView(APIView):
    permission_classes = [IsAuthenticated, IsAdminIT]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reset_password"

    @extend_schema(
        summary="Réinitialiser le mot de passe d'un employé",
        request=ResetPasswordSerializer,
        responses={200: MessageSerializer},
        tags=["Organisation - Employés"],
    )
    def post(self, request, pk):
        employe = get_object_or_404(Employe, pk=pk)
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        services.reinitialiser_mot_de_passe(
            employe,
            nouveau_mot_de_passe=serializer.validated_data["nouveau_mot_de_passe"],
        )
        return Response({"detail": "Mot de passe réinitialisé."})
