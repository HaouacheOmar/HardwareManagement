from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.organization.models import Departement, Employe


class DepartementSerializer(serializers.ModelSerializer):
    """Serializer for reading, creating, and updating departments."""

    class Meta:
        model = Departement
        fields = [
            "id",
            "nom_departement",
            "code_departement",
            "est_service_it",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class DepartementSummarySerializer(serializers.ModelSerializer):
    """Compact department representation for nested responses."""

    class Meta:
        model = Departement
        fields = ["id", "nom_departement", "code_departement", "est_service_it"]


class LoginSerializer(serializers.Serializer):
    """Validates email/password credentials and attaches the authenticated user."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate(self, attrs):
        email = attrs.get("email", "").strip().lower()
        password = attrs.get("password")

        user = authenticate(
            request=self.context.get("request"),
            email=email,
            password=password,
        )
        if not user:
            raise serializers.ValidationError(
                "Identifiants invalides.", code="authorization"
            )
        if not user.est_actif:
            raise serializers.ValidationError(
                "Ce compte employé est désactivé.", code="authorization"
            )

        attrs["user"] = user
        return attrs


class EmployeProfileSerializer(serializers.ModelSerializer):
    """Read serializer for employee profile and list/detail endpoints."""

    departement = DepartementSummarySerializer(read_only=True)
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = Employe
        fields = [
            "id",
            "nom",
            "prenom",
            "email",
            "telephone",
            "role",
            "role_display",
            "departement",
            "est_actif",
            "is_staff",
            "date_creation",
            "last_login",
        ]
        read_only_fields = fields


class EmployeSummarySerializer(serializers.ModelSerializer):
    """Compact employee representation for nested audit/movement responses."""

    class Meta:
        model = Employe
        fields = ["id", "nom", "prenom", "email", "role"]


class EmployeCreateSerializer(serializers.ModelSerializer):
    """Write serializer for creating a new employee account (Admin IT)."""

    password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
        style={"input_type": "password"},
    )
    departement_id = serializers.PrimaryKeyRelatedField(
        source="departement",
        queryset=Departement.objects.all(),
    )

    class Meta:
        model = Employe
        fields = [
            "id",
            "departement_id",
            "nom",
            "prenom",
            "email",
            "telephone",
            "role",
            "est_actif",
            "password",
        ]
        read_only_fields = ["id"]

    def validate_email(self, value):
        return value.strip().lower()


class EmployeUpdateSerializer(serializers.ModelSerializer):
    """Write serializer for updating an existing employee account (Admin IT)."""

    departement_id = serializers.PrimaryKeyRelatedField(
        source="departement",
        queryset=Departement.objects.all(),
        required=False,
    )

    class Meta:
        model = Employe
        fields = [
            "departement_id",
            "nom",
            "prenom",
            "email",
            "telephone",
            "role",
            "est_actif",
        ]

    def validate_email(self, value):
        return value.strip().lower()


class ChangePasswordSerializer(serializers.Serializer):
    """Validates password change requested by the authenticated employee."""

    old_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    new_password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
        style={"input_type": "password"},
    )
    confirm_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate_old_password(self, value):
        user = self.context.get("request").user
        if not user.check_password(value):
            raise serializers.ValidationError("L'ancien mot de passe est incorrect.")
        return value

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Les nouveaux mots de passe ne correspondent pas."}
            )
        if attrs["old_password"] == attrs["new_password"]:
            raise serializers.ValidationError(
                {
                    "new_password": (
                        "Le nouveau mot de passe doit être différent de l'ancien."
                    )
                }
            )
        return attrs


class EmployeResetPasswordSerializer(serializers.Serializer):
    """Validates Admin IT password reset for an employee."""

    new_password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
        style={"input_type": "password"},
    )
    confirm_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Les mots de passe ne correspondent pas."}
            )
        return attrs


class EmployeToggleActiveSerializer(serializers.Serializer):
    """Optional payload to explicitly set employee active status."""

    est_actif = serializers.BooleanField(required=False)
