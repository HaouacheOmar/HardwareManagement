"""Validation et sérialisation des mouvements de stock."""

from __future__ import annotations

from rest_framework import serializers

from apps.catalog.models import (
    Consommable,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.catalog.serializers import (
    ConsommableSummarySerializer,
    InvestissementSummarySerializer,
    TypeConsommableSummarySerializer,
    TypeInvestissementSummarySerializer,
)
from apps.organization.models import Departement, Employe
from apps.organization.serializers import (
    DepartementSummarySerializer,
    EmployeSummarySerializer,
)

from .models import (
    Affectation,
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)

# ---------------------------------------------------------------------------
# Approvisionnements
# ---------------------------------------------------------------------------


class ApprovisionnementDetailSerializer(serializers.ModelSerializer):
    """Restitution complète d'une entrée en stock."""

    employe_operateur = EmployeSummarySerializer(read_only=True)
    type_investissement = TypeInvestissementSummarySerializer(read_only=True)
    type_consommable = TypeConsommableSummarySerializer(read_only=True)
    type_mouvement_display = serializers.CharField(
        source="get_type_mouvement_display", read_only=True
    )

    class Meta:
        model = Approvisionnement
        fields = [
            "id",
            "employe_operateur",
            "type_investissement",
            "type_consommable",
            "type_mouvement",
            "type_mouvement_display",
            "date_mouvement",
            "quantite_ajoutee",
            "observation",
        ]
        read_only_fields = fields


class EquipementApprovisionnementSerializer(serializers.Serializer):
    """Description d'un appareil physique reçu lors d'un approvisionnement."""

    code_inventaire = serializers.CharField(max_length=100)
    numero_serie = serializers.CharField(
        max_length=100, required=False, allow_blank=True, allow_null=True
    )
    date_acquisition = serializers.DateField(required=False)
    compteur_actuel = serializers.IntegerField(
        min_value=0, required=False, allow_null=True
    )


class UniteConsommableSerializer(serializers.Serializer):
    """Description d'une pièce physique de consommable reçue en stock."""

    code_barre_lot = serializers.CharField(
        max_length=100, required=False, allow_blank=True, allow_null=True
    )


class ApprovisionnementCreateSerializer(serializers.Serializer):
    """Validation d'une entrée en stock (stockage initial ou restockage)."""

    type_investissement_id = serializers.PrimaryKeyRelatedField(
        source="type_investissement",
        queryset=TypeInvestissement.objects.all(),
        required=False,
        allow_null=True,
    )
    type_consommable_id = serializers.PrimaryKeyRelatedField(
        source="type_consommable",
        queryset=TypeConsommable.objects.all(),
        required=False,
        allow_null=True,
    )
    type_mouvement = serializers.ChoiceField(
        choices=Approvisionnement.TypeMouvement.choices
    )
    quantite_ajoutee = serializers.IntegerField(min_value=1)
    observation = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    equipements = EquipementApprovisionnementSerializer(
        many=True, required=False, default=list
    )
    consommables = UniteConsommableSerializer(
        many=True, required=False, default=list
    )

    def validate(self, attrs: dict) -> dict:
        type_investissement = attrs.get("type_investissement")
        type_consommable = attrs.get("type_consommable")
        quantite = attrs["quantite_ajoutee"]
        equipements = attrs.get("equipements") or []
        consommables = attrs.get("consommables") or []

        if (type_investissement is None) == (type_consommable is None):
            raise serializers.ValidationError(
                "Vous devez cibler exactement un type d'investissement ou un "
                "type de consommable."
            )

        if type_investissement is not None:
            if consommables:
                raise serializers.ValidationError(
                    {
                        "consommables": (
                            "Un approvisionnement d'investissement ne peut pas "
                            "contenir de consommables."
                        )
                    }
                )
            if len(equipements) != quantite:
                raise serializers.ValidationError(
                    {
                        "equipements": (
                            "Le nombre d'équipements fournis doit être égal à "
                            "la quantité ajoutée."
                        )
                    }
                )
            codes = [equipement["code_inventaire"] for equipement in equipements]
            if len(set(codes)) != len(codes):
                raise serializers.ValidationError(
                    {"equipements": "Les codes d'inventaire doivent être uniques."}
                )
        else:
            if equipements:
                raise serializers.ValidationError(
                    {
                        "equipements": (
                            "Un approvisionnement de consommable ne peut pas "
                            "contenir d'équipements."
                        )
                    }
                )
            if type_consommable.est_tracable_unitairement:
                if len(consommables) != quantite:
                    raise serializers.ValidationError(
                        {
                            "consommables": (
                                "Le nombre d'unités fournies doit être égal à "
                                "la quantité ajoutée."
                            )
                        }
                    )
            elif consommables:
                raise serializers.ValidationError(
                    {
                        "consommables": (
                            "Un consommable non traçable unitairement ne peut "
                            "pas créer d'unités physiques."
                        )
                    }
                )

        return attrs


# ---------------------------------------------------------------------------
# Affectations
# ---------------------------------------------------------------------------


class LigneAffectationDetailSerializer(serializers.ModelSerializer):
    """Ligne de bon d'affectation (appareil physique)."""

    investissement = InvestissementSummarySerializer(read_only=True)

    class Meta:
        model = LigneAffectation
        fields = ["id", "investissement"]


class AffectationDetailSerializer(serializers.ModelSerializer):
    """Restitution complète d'un bon d'affectation."""

    dept_source = DepartementSummarySerializer(read_only=True)
    dept_destinataire = DepartementSummarySerializer(read_only=True)
    employe_operateur = EmployeSummarySerializer(read_only=True)
    employe_transmetteur = EmployeSummarySerializer(read_only=True)
    lignes = LigneAffectationDetailSerializer(many=True, read_only=True)

    class Meta:
        model = Affectation
        fields = [
            "id",
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
            "employe_transmetteur",
            "date_affectation",
            "transporteur",
            "observation",
            "lignes",
        ]
        read_only_fields = fields


class AffectationCreateSerializer(serializers.Serializer):
    """Validation d'un bon d'affectation d'investissements."""

    dept_source_id = serializers.PrimaryKeyRelatedField(
        source="dept_source",
        queryset=Departement.objects.all(),
    )
    dept_destinataire_id = serializers.PrimaryKeyRelatedField(
        source="dept_destinataire",
        queryset=Departement.objects.all(),
    )
    employe_transmetteur_id = serializers.PrimaryKeyRelatedField(
        source="employe_transmetteur",
        queryset=Employe.objects.filter(est_actif=True),
    )
    transporteur = serializers.CharField(
        max_length=255, required=False, allow_blank=True, allow_null=True
    )
    observation = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    investissement_ids = serializers.PrimaryKeyRelatedField(
        source="investissements",
        queryset=Investissement.objects.all(),
        many=True,
        allow_empty=False,
    )

    def validate_investissement_ids(self, value: list[Investissement]) -> list[Investissement]:
        if len({investissement.pk for investissement in value}) != len(value):
            raise serializers.ValidationError(
                "La liste des investissements contient des doublons."
            )
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs["dept_source"].pk == attrs["dept_destinataire"].pk:
            raise serializers.ValidationError(
                {
                    "dept_destinataire_id": (
                        "Le département destinataire doit être différent du "
                        "département émetteur."
                    )
                }
            )
        return attrs


# ---------------------------------------------------------------------------
# Dotations
# ---------------------------------------------------------------------------


class LigneDotationDetailSerializer(serializers.ModelSerializer):
    """Ligne de bon de dotation (quantité par type de consommable)."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)

    class Meta:
        model = LigneDotation
        fields = ["id", "type_consommable", "quantite_dotee"]


class AttributionConsommableDetailSerializer(serializers.ModelSerializer):
    """Pièce physique traçable remise lors d'une dotation."""

    consommable = ConsommableSummarySerializer(read_only=True)

    class Meta:
        model = AttributionConsommable
        fields = ["id", "consommable"]


class DotationDetailSerializer(serializers.ModelSerializer):
    """Restitution complète d'un bon de dotation."""

    dept_source = DepartementSummarySerializer(read_only=True)
    dept_destinataire = DepartementSummarySerializer(read_only=True)
    employe_operateur = EmployeSummarySerializer(read_only=True)
    employe_transmetteur = EmployeSummarySerializer(read_only=True)
    lignes = LigneDotationDetailSerializer(many=True, read_only=True)
    attributions = AttributionConsommableDetailSerializer(many=True, read_only=True)

    class Meta:
        model = Dotation
        fields = [
            "id",
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
            "employe_transmetteur",
            "date_dotation",
            "transporteur",
            "observation",
            "lignes",
            "attributions",
        ]
        read_only_fields = fields


class LigneDotationCreateSerializer(serializers.Serializer):
    """Ligne d'entrée d'un bon de dotation."""

    type_consommable_id = serializers.PrimaryKeyRelatedField(
        source="type_consommable",
        queryset=TypeConsommable.objects.all(),
    )
    quantite_dotee = serializers.IntegerField(min_value=1)
    consommable_ids = serializers.PrimaryKeyRelatedField(
        source="consommables",
        queryset=Consommable.objects.all(),
        many=True,
        required=False,
        default=list,
    )

    def validate(self, attrs: dict) -> dict:
        type_consommable = attrs["type_consommable"]
        unites = attrs.get("consommables") or []
        quantite = attrs["quantite_dotee"]

        if len({unite.pk for unite in unites}) != len(unites):
            raise serializers.ValidationError(
                {"consommable_ids": "La liste des consommables contient des doublons."}
            )

        if type_consommable.est_tracable_unitairement:
            if len(unites) != quantite:
                raise serializers.ValidationError(
                    {
                        "consommable_ids": (
                            "Le nombre d'unités doit être égal à la quantité dotée."
                        )
                    }
                )
            if any(unite.type_consommable_id != type_consommable.pk for unite in unites):
                raise serializers.ValidationError(
                    {
                        "consommable_ids": (
                            "Toutes les unités doivent appartenir au type de "
                            "consommable sélectionné."
                        )
                    }
                )
        elif unites:
            raise serializers.ValidationError(
                {
                    "consommable_ids": (
                        "Un consommable non traçable unitairement ne peut pas "
                        "référencer d'unités physiques."
                    )
                }
            )

        return attrs


class DotationCreateSerializer(serializers.Serializer):
    """Validation d'un bon de dotation de consommables."""

    dept_source_id = serializers.PrimaryKeyRelatedField(
        source="dept_source",
        queryset=Departement.objects.all(),
    )
    dept_destinataire_id = serializers.PrimaryKeyRelatedField(
        source="dept_destinataire",
        queryset=Departement.objects.all(),
    )
    employe_transmetteur_id = serializers.PrimaryKeyRelatedField(
        source="employe_transmetteur",
        queryset=Employe.objects.filter(est_actif=True),
    )
    transporteur = serializers.CharField(
        max_length=255, required=False, allow_blank=True, allow_null=True
    )
    observation = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    lignes = LigneDotationCreateSerializer(many=True, allow_empty=False)

    def validate_lignes(self, value: list[dict]) -> list[dict]:
        type_ids = [ligne["type_consommable"].pk for ligne in value]
        if len(set(type_ids)) != len(type_ids):
            raise serializers.ValidationError(
                "Chaque type de consommable ne peut apparaître qu'une seule fois "
                "par dotation."
            )
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs["dept_source"].pk == attrs["dept_destinataire"].pk:
            raise serializers.ValidationError(
                {
                    "dept_destinataire_id": (
                        "Le département destinataire doit être différent du "
                        "département émetteur."
                    )
                }
            )
        return attrs
