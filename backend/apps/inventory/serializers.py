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
from apps.inventory.models import (
    Affectation,
    Approvisionnement,
    AttributionConsommable,
    Dotation,
    LigneAffectation,
    LigneDotation,
)
from apps.organization.models import Departement, Employe
from apps.organization.serializers import (
    DepartementSummarySerializer,
    EmployeSummarySerializer,
)


class ApprovisionnementDetailSerializer(serializers.ModelSerializer):
    """Read serializer for stock intake movements."""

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


class ApprovisionnementCreateSerializer(serializers.Serializer):
    """Write serializer for recording an initial stock or restock movement."""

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

    def validate(self, attrs):
        type_inv = attrs.get("type_investissement")
        type_cons = attrs.get("type_consommable")
        if bool(type_inv) == bool(type_cons):
            raise serializers.ValidationError(
                "Vous devez cibler exactement un type d'investissement ou un type de consommable."
            )
        return attrs


class LigneAffectationDetailSerializer(serializers.ModelSerializer):
    """Read serializer for an equipment assignment line."""

    investissement = InvestissementSummarySerializer(read_only=True)

    class Meta:
        model = LigneAffectation
        fields = ["id", "investissement"]


class AffectationDetailSerializer(serializers.ModelSerializer):
    """Read serializer for equipment assignment vouchers."""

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
            "observation",
            "lignes",
        ]
        read_only_fields = fields


class AffectationCreateSerializer(serializers.Serializer):
    """Write serializer for creating an equipment assignment voucher."""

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
    observation = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    investissement_ids = serializers.PrimaryKeyRelatedField(
        source="investissements",
        queryset=Investissement.objects.all(),
        many=True,
        allow_empty=False,
    )

    def validate_investissements(self, value):
        if len({inv.pk for inv in value}) != len(value):
            raise serializers.ValidationError(
                "La liste des investissements contient des doublons."
            )
        return value

    def validate(self, attrs):
        if attrs["dept_source"] == attrs["dept_destinataire"]:
            raise serializers.ValidationError(
                {
                    "dept_destinataire_id": (
                        "Le département destinataire doit être différent du département émetteur."
                    )
                }
            )
        return attrs


class LigneDotationDetailSerializer(serializers.ModelSerializer):
    """Read serializer for a consumable allocation line."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)

    class Meta:
        model = LigneDotation
        fields = ["id", "type_consommable", "quantite_dotee"]


class AttributionConsommableDetailSerializer(serializers.ModelSerializer):
    """Read serializer for unit-tracked consumables assigned to an allocation."""

    consommable = ConsommableSummarySerializer(read_only=True)

    class Meta:
        model = AttributionConsommable
        fields = ["id", "consommable"]


class DotationDetailSerializer(serializers.ModelSerializer):
    """Read serializer for consumable allocation vouchers."""

    dept_source = DepartementSummarySerializer(read_only=True)
    dept_destinataire = DepartementSummarySerializer(read_only=True)
    employe_operateur = EmployeSummarySerializer(read_only=True)
    employe_transmetteur = EmployeSummarySerializer(read_only=True)
    lignes = LigneDotationDetailSerializer(many=True, read_only=True)
    attributions = AttributionConsommableDetailSerializer(
        many=True, read_only=True
    )

    class Meta:
        model = Dotation
        fields = [
            "id",
            "dept_source",
            "dept_destinataire",
            "employe_operateur",
            "employe_transmetteur",
            "date_dotation",
            "observation",
            "lignes",
            "attributions",
        ]
        read_only_fields = fields


class LigneDotationCreateSerializer(serializers.Serializer):
    """Input line for creating a consumable allocation."""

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

    def validate_consommables(self, value):
        if len({cons.pk for cons in value}) != len(value):
            raise serializers.ValidationError(
                "La liste des consommables contient des doublons."
            )
        return value


class DotationCreateSerializer(serializers.Serializer):
    """Write serializer for creating a consumable allocation voucher."""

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
    observation = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True
    )
    lignes = LigneDotationCreateSerializer(many=True, allow_empty=False)

    def validate_lignes(self, value):
        type_ids = [ligne["type_consommable"].pk for ligne in value]
        if len(set(type_ids)) != len(type_ids):
            raise serializers.ValidationError(
                "Chaque type de consommable ne peut apparaître qu'une seule fois par dotation."
            )
        return value

    def validate(self, attrs):
        if attrs["dept_source"] == attrs["dept_destinataire"]:
            raise serializers.ValidationError(
                {
                    "dept_destinataire_id": (
                        "Le département destinataire doit être différent du département émetteur."
                    )
                }
            )
        return attrs
