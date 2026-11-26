from rest_framework import serializers

from apps.catalog.models import Consommable, Investissement, TypeConsommable
from apps.catalog.serializers import (
    ConsommableSummarySerializer,
    InvestissementSummarySerializer,
    TypeConsommableSummarySerializer,
)
from apps.organization.models import Departement
from apps.organization.serializers import (
    DepartementSummarySerializer,
    EmployeSummarySerializer,
)
from apps.tracking.models import (
    InstallationConsommable,
    ReleveCompteur,
    RetourConsommable,
)


class InstallationConsommableDetailSerializer(serializers.ModelSerializer):
    """Read serializer for consumable installations on physical equipment."""

    consommable = ConsommableSummarySerializer(read_only=True)
    investissement = InvestissementSummarySerializer(read_only=True)
    usage_compteur = serializers.SerializerMethodField()

    class Meta:
        model = InstallationConsommable
        fields = [
            "id",
            "consommable",
            "investissement",
            "date_installation",
            "date_retrait",
            "compteur_inv_debut",
            "compteur_inv_fin",
            "usage_compteur",
        ]
        read_only_fields = fields

    def get_usage_compteur(self, obj):
        if obj.compteur_inv_fin is None:
            return None
        return obj.compteur_inv_fin - obj.compteur_inv_debut


class InstallationConsommableCreateSerializer(serializers.Serializer):
    """Write serializer for installing a unit-tracked consumable on equipment."""

    consommable_id = serializers.PrimaryKeyRelatedField(
        source="consommable",
        queryset=Consommable.objects.all(),
    )
    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    compteur_inv_debut = serializers.IntegerField(min_value=0)


class RetirerConsommableSerializer(serializers.Serializer):
    """Write serializer for removing an installed consumable from equipment."""

    compteur_inv_fin = serializers.IntegerField(min_value=0)
    date_retrait = serializers.DateTimeField(required=False, allow_null=True)


class ReleveCompteurDetailSerializer(serializers.ModelSerializer):
    """Read serializer for periodic equipment meter readings."""

    investissement = InvestissementSummarySerializer(read_only=True)
    consommation_periode = serializers.SerializerMethodField()

    class Meta:
        model = ReleveCompteur
        fields = [
            "id",
            "investissement",
            "date_debut_periode",
            "date_fin_periode",
            "compteur_debut",
            "compteur_fin",
            "consommation_periode",
        ]
        read_only_fields = fields

    def get_consommation_periode(self, obj) -> int:
        return obj.compteur_fin - obj.compteur_debut


class ReleveCompteurCreateSerializer(serializers.Serializer):
    """Write serializer for recording a periodic equipment meter reading."""

    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    date_debut_periode = serializers.DateField()
    date_fin_periode = serializers.DateField()
    compteur_debut = serializers.IntegerField(min_value=0)
    compteur_fin = serializers.IntegerField(min_value=0)

    def validate(self, attrs):
        if attrs["date_fin_periode"] < attrs["date_debut_periode"]:
            raise serializers.ValidationError(
                {
                    "date_fin_periode": (
                        "La date de fin doit être postérieure ou égale à la date de début."
                    )
                }
            )
        if attrs["compteur_fin"] < attrs["compteur_debut"]:
            raise serializers.ValidationError(
                {
                    "compteur_fin": (
                        "Le compteur de fin doit être supérieur ou égal au compteur de début."
                    )
                }
            )
        return attrs


class RetourConsommableDetailSerializer(serializers.ModelSerializer):
    """Read serializer for consumable return dossiers and IT audit verdicts."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)
    consommable = ConsommableSummarySerializer(read_only=True)
    departement_retour = DepartementSummarySerializer(read_only=True)
    employe_it = EmployeSummarySerializer(read_only=True)
    verdict_diagnostic_display = serializers.CharField(
        source="get_verdict_diagnostic_display", read_only=True
    )

    class Meta:
        model = RetourConsommable
        fields = [
            "id",
            "type_consommable",
            "consommable",
            "departement_retour",
            "employe_it",
            "date_retour",
            "quantite_retournee",
            "motif_retour",
            "usage_declare_dept",
            "usage_verifie_inv",
            "verdict_diagnostic",
            "verdict_diagnostic_display",
            "commentaire_it",
        ]
        read_only_fields = fields


class RetourConsommableCreateSerializer(serializers.Serializer):
    """Write serializer for declaring a consumable return from a department."""

    type_consommable_id = serializers.PrimaryKeyRelatedField(
        source="type_consommable",
        queryset=TypeConsommable.objects.all(),
    )
    consommable_id = serializers.PrimaryKeyRelatedField(
        source="consommable",
        queryset=Consommable.objects.all(),
        required=False,
        allow_null=True,
    )
    departement_retour_id = serializers.PrimaryKeyRelatedField(
        source="departement_retour",
        queryset=Departement.objects.all(),
    )
    quantite_retournee = serializers.IntegerField(min_value=1)
    motif_retour = serializers.CharField(max_length=500)
    usage_declare_dept = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )


class DiagnostiquerRetourSerializer(serializers.Serializer):
    """Write serializer for IT technical audit of a consumable return."""

    verdict_diagnostic = serializers.ChoiceField(
        choices=RetourConsommable.VerdictDiagnostic.choices
    )
    usage_verifie_inv = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )
    commentaire_it = serializers.CharField(
        required=False, allow_blank=True, allow_null=True
    )
