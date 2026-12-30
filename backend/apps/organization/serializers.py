"""Validation et sérialisation de l'organisation et de l'authentification."""

from __future__ import annotations

from rest_framework import serializers

from apps.core.bruteforce import (
    register_failed_attempt,
    remaining_lockout_seconds,
    reset_failed_attempts,
)
from apps.core.exceptions import AuthentificationError, TropDeTentativesError

from .models import Departement, Employe, Role, RoleMetier
from .rbac import user_permissions


class MessageSerializer(serializers.Serializer):
    """Réponse neutre `{detail: ...}` utilisée par les actions métier."""

    detail = serializers.CharField()


class DepartementSummarySerializer(serializers.ModelSerializer):
    """Représentation compacte utilisée par les autres domaines (inventory, catalog)."""

    class Meta:
        model = Departement
        fields = ("id", "nom_departement", "code_departement", "est_service_it")


class DepartementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Departement
        fields = ("id", "nom_departement", "code_departement", "est_service_it")
        read_only_fields = ("id",)

    def validate_code_departement(self, value: str) -> str:
        return value.strip().upper()


class EmployeSummarySerializer(serializers.ModelSerializer):
    """Identité minimale d'un employé dans les bons de mouvement."""

    nom_complet = serializers.CharField(read_only=True)

    class Meta:
        model = Employe
        fields = ("id", "nom", "prenom", "nom_complet", "email", "role")


class EmployeProfileSerializer(serializers.ModelSerializer):
    departement = DepartementSerializer(read_only=True)
    nom_complet = serializers.CharField(read_only=True)
    role_libelle = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = Employe
        fields = (
            "id",
            "email",
            "nom",
            "prenom",
            "nom_complet",
            "telephone",
            "role",
            "role_libelle",
            "permissions",
            "est_actif",
            "departement",
            "date_creation",
        )
        read_only_fields = fields

    def _roles_par_code(self) -> dict[str, RoleMetier]:
        """Charge tous les rôles une seule fois, même pour une longue liste."""
        if "roles_par_code" not in self.context:
            self.context["roles_par_code"] = {
                role.code: role for role in RoleMetier.objects.all()
            }
        return self.context["roles_par_code"]

    def get_role_libelle(self, obj: Employe) -> str:
        role = self._roles_par_code().get(obj.role)
        if role is not None and role.libelle:
            return role.libelle
        return dict(Role.choices).get(obj.role, obj.role)

    def get_permissions(self, obj: Employe) -> list[str]:
        return list(user_permissions(obj, roles=self._roles_par_code()))


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        email = attrs["email"].strip().lower()

        lockout = remaining_lockout_seconds(email)
        if lockout:
            raise TropDeTentativesError(lockout)

        employe = (
            Employe.objects.select_related("departement")
            .filter(email__iexact=email)
            .first()
        )

        if employe is None or not employe.check_password(attrs["password"]):
            lockout = register_failed_attempt(email)
            if lockout:
                raise TropDeTentativesError(lockout)
            raise AuthentificationError(
                "Email ou mot de passe incorrect.",
                code="invalid_credentials",
            )

        if not employe.est_actif:
            raise AuthentificationError(
                "Ce compte employé est désactivé.",
                code="account_disabled",
            )

        reset_failed_attempts(email)
        attrs["user"] = employe
        return attrs


class EmployeWriteSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, trim_whitespace=False)

    class Meta:
        model = Employe
        fields = (
            "nom",
            "prenom",
            "email",
            "telephone",
            "role",
            "departement",
            "password",
        )

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate(self, attrs):
        if self.instance is None and not attrs.get("password"):
            raise serializers.ValidationError(
                {"password": "Le mot de passe est obligatoire à la création."}
            )
        return attrs


class ResetPasswordSerializer(serializers.Serializer):
    """Nouveau mot de passe, saisi deux fois pour éviter les fautes de frappe."""

    nouveau_mot_de_passe = serializers.CharField(write_only=True, trim_whitespace=False)
    confirmation = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        if attrs["nouveau_mot_de_passe"] != attrs["confirmation"]:
            raise serializers.ValidationError(
                {"confirmation": "La confirmation ne correspond pas au nouveau mot de passe."}
            )
        return attrs


class ChangePasswordSerializer(ResetPasswordSerializer):
    """Même saisie, avec en plus l'ancien mot de passe de l'employé connecté."""

    ancien_mot_de_passe = serializers.CharField(write_only=True, trim_whitespace=False)


class ProfilSerializer(serializers.ModelSerializer):
    """Informations que l'employé peut modifier lui-même."""

    class Meta:
        model = Employe
        fields = ("nom", "prenom", "telephone")


class ToggleActiveSerializer(serializers.Serializer):
    est_actif = serializers.BooleanField()


class RoleMetierSerializer(serializers.ModelSerializer):
    """Rôle fonctionnel personnel ou système avec ses privilèges."""

    code = serializers.CharField(required=False, allow_blank=True, max_length=50)
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=255
    )
    permissions = serializers.ListField(
        child=serializers.CharField(), required=False
    )

    class Meta:
        model = RoleMetier
        fields = (
            "id",
            "code",
            "libelle",
            "description",
            "est_systeme",
            "permissions",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "est_systeme", "created_at", "updated_at")


class RolePermissionCatalogueSerializer(serializers.Serializer):
    code = serializers.CharField()
    libelle = serializers.CharField()
    categorie = serializers.CharField()
    description = serializers.CharField()
