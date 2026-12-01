"""Validation et sérialisation du suivi d'exploitation."""

from __future__ import annotations

from rest_framework import serializers

from apps.catalog.models import Consommable, Investissement, TypeConsommable
from apps.catalog.serializers import (
    ConsommableSummarySerializer,
    InvestissementSummarySerializer,
    TypeConsommableSummarySerializer,
)
from apps.organization.serializers import (
    DepartementSummarySerializer,
    EmployeSummarySerializer,
)

from .models import InstallationConsommable, ReleveCompteur, RetourConsommable

# ---------------------------------------------------------------------------
# Installations
# ---------------------------------------------------------------------------


class InstallationConsommableDetailSerializer(serializers.ModelSerializer):
    """Restitution d'une pose ou d'un retrait de consommable."""

    consommable = ConsommableSummarySerializer(read_only=True)
    investissement = InvestissementSummarySerializer(read_only=True)
    est_active = serializers.BooleanField(read_only=True)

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
            "est_active",
        ]
        read_only_fields = fields


class InstallationConsommableCreateSerializer(serializers.Serializer):
    """Validation de la pose d'un consommable sur un équipement."""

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
    """Validation du retrait d'un consommable installé."""

    compteur_inv_fin = serializers.IntegerField(min_value=0)
    date_retrait = serializers.DateTimeField(required=False, allow_null=True)


# ---------------------------------------------------------------------------
# Relevés de compteurs
# ---------------------------------------------------------------------------


class ReleveCompteurDetailSerializer(serializers.ModelSerializer):
    """Restitution d'un relevé périodique de compteur."""

    investissement = InvestissementSummarySerializer(read_only=True)
    consommation = serializers.IntegerField(read_only=True)

    class Meta:
        model = ReleveCompteur
        fields = [
            "id",
            "investissement",
            "date_debut_periode",
            "date_fin_periode",
            "compteur_debut",
            "compteur_fin",
            "consommation",
        ]
        read_only_fields = fields


class ReleveCompteurCreateSerializer(serializers.Serializer):
    """Validation d'un relevé périodique de compteur."""

    investissement_id = serializers.PrimaryKeyRelatedField(
        source="investissement",
        queryset=Investissement.objects.all(),
    )
    date_debut_periode = serializers.DateField()
    date_fin_periode = serializers.DateField()
    compteur_debut = serializers.IntegerField(min_value=0)
    compteur_fin = serializers.IntegerField(min_value=0)

    def validate(self, attrs: dict) -> dict:
        if attrs["date_fin_periode"] < attrs["date_debut_periode"]:
            raise serializers.ValidationError(
                {
                    "date_fin_periode": (
                        "La date de fin doit être postérieure ou égale à la "
                        "date de début."
                    )
                }
            )
        if attrs["compteur_fin"] < attrs["compteur_debut"]:
            raise serializers.ValidationError(
                {
                    "compteur_fin": (
                        "Le compteur de fin doit être supérieur ou égal au "
                        "compteur de début."
                    )
                }
            )
        return attrs


# ---------------------------------------------------------------------------
# Retours de consommables
# ---------------------------------------------------------------------------


class RetourConsommableDetailSerializer(serializers.ModelSerializer):
    """Restitution d'un dossier de retour et de son diagnostic."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)
    consommable = ConsommableSummarySerializer(read_only=True)
    departement_retour = DepartementSummarySerializer(read_only=True)
    employe_it = EmployeSummarySerializer(read_only=True)
    verdict_diagnostic_display = serializers.CharField(
        source="get_verdict_diagnostic_display", read_only=True
    )
    est_traite = serializers.BooleanField(read_only=True)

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
            "est_traite",
        ]
        read_only_fields = fields


class RetourConsommableCreateSerializer(serializers.Serializer):
    """Validation de la déclaration d'un retour par un département."""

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
    quantite_retournee = serializers.IntegerField(min_value=1)
    motif_retour = serializers.CharField(max_length=500)
    usage_declare_dept = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )

    def validate(self, attrs: dict) -> dict:
        type_consommable = attrs["type_consommable"]
        consommable = attrs.get("consommable")
        quantite = attrs["quantite_retournee"]

        if type_consommable.est_tracable_unitairement:
            if consommable is None:
                raise serializers.ValidationError(
                    {
                        "consommable_id": (
                            "Une pièce physique précise est obligatoire pour "
                            "un consommable traçable unitairement."
                        )
                    }
                )
            if quantite != 1:
                raise serializers.ValidationError(
                    {
                        "quantite_retournee": (
                            "La quantité retournée d'un consommable traçable "
                            "est toujours 1."
                        )
                    }
                )
            if consommable.type_consommable_id != type_consommable.pk:
                raise serializers.ValidationError(
                    {
                        "consommable_id": (
                            "Le consommable ne correspond pas au type déclaré."
                        )
                    }
                )
        elif consommable is not None:
            raise serializers.ValidationError(
                {
                    "consommable_id": (
                        "Un consommable non traçable ne référence pas de pièce "
                        "physique."
                    )
                }
            )

        return attrs


class RetourDiagnosticSerializer(serializers.Serializer):
    """Validation du verdict technique d'un retour."""

    verdict_diagnostic = serializers.ChoiceField(
        choices=RetourConsommable.VerdictDiagnostic.choices,
        required=False,
        allow_null=True,
    )
    commentaire_it = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    compteur_inv_fin = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )
