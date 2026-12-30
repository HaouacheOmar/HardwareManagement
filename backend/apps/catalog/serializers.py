from rest_framework import serializers

from apps.catalog.models import (
    Compatibilite,
    Consommable,
    HistoriqueStatutInvestissement,
    Investissement,
    TypeConsommable,
    TypeInvestissement,
)
from apps.core.limites import IdListField
from apps.organization.models import Departement
from apps.organization.serializers import (
    DepartementSummarySerializer,
    EmployeSummarySerializer,
)


class StockAlertSerializerMixin:
    """Calcul et contrôle du seuil d'alerte, communs aux deux types du catalogue."""

    def get_est_en_alerte(self, obj) -> bool:
        return obj.quantite_stock_actuelle <= obj.seuil_alerte

    def validate_seuil_alerte(self, value):
        if value < 0:
            raise serializers.ValidationError(
                "Le seuil d'alerte doit être positif ou nul."
            )
        return value


class TypeConsommableSerializer(StockAlertSerializerMixin, serializers.ModelSerializer):
    """Type de consommable du catalogue."""

    categorie_display = serializers.CharField(
        source="get_categorie_display", read_only=True
    )
    unite_mesure_display = serializers.CharField(
        source="get_unite_mesure_display", read_only=True
    )
    unite_usage_display = serializers.CharField(
        source="get_unite_usage_display", read_only=True
    )
    est_en_alerte = serializers.SerializerMethodField()

    class Meta:
        model = TypeConsommable
        fields = [
            "id",
            "designation",
            "categorie",
            "categorie_display",
            "reference",
            "unite_mesure",
            "unite_mesure_display",
            "unite_usage",
            "unite_usage_display",
            "rendement_theorique",
            "est_tracable_unitairement",
            "quantite_stock_actuelle",
            "seuil_alerte",
            "est_en_alerte",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "quantite_stock_actuelle",
            "created_at",
            "updated_at",
        ]

    def validate_rendement_theorique(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError(
                "Le rendement théorique doit être strictement positif."
            )
        return value


class TypeConsommableSummarySerializer(serializers.ModelSerializer):
    """Type de consommable, version courte pour les listes."""

    class Meta:
        model = TypeConsommable
        fields = [
            "id",
            "designation",
            "categorie",
            "reference",
            "unite_mesure",
            "est_tracable_unitairement",
        ]


class TypeInvestissementSerializer(
    StockAlertSerializerMixin, serializers.ModelSerializer
):
    """Type d'équipement du catalogue."""

    categorie_display = serializers.CharField(
        source="get_categorie_display", read_only=True
    )
    unite_compteur_display = serializers.CharField(
        source="get_unite_compteur_display", read_only=True
    )
    est_en_alerte = serializers.SerializerMethodField()

    class Meta:
        model = TypeInvestissement
        fields = [
            "id",
            "designation",
            "categorie",
            "categorie_display",
            "marque",
            "reference",
            "unite_compteur",
            "unite_compteur_display",
            "quantite_stock_actuelle",
            "seuil_alerte",
            "est_en_alerte",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "quantite_stock_actuelle",
            "created_at",
            "updated_at",
        ]

class TypeInvestissementSummarySerializer(serializers.ModelSerializer):
    """Type d'équipement, version courte pour les listes."""

    class Meta:
        model = TypeInvestissement
        fields = [
            "id",
            "designation",
            "categorie",
            "marque",
            "reference",
            "unite_compteur",
        ]


class TypeInvestissementDetailSerializer(TypeInvestissementSerializer):
    """Type d'équipement avec ses consommables compatibles."""

    consommables_compatibles = TypeConsommableSummarySerializer(
        many=True, read_only=True
    )

    class Meta(TypeInvestissementSerializer.Meta):
        fields = TypeInvestissementSerializer.Meta.fields + [
            "consommables_compatibles",
        ]


class CompatibiliteSerializer(serializers.ModelSerializer):
    """Règle de compatibilité, en lecture."""

    type_investissement = TypeInvestissementSummarySerializer(read_only=True)
    type_consommable = TypeConsommableSummarySerializer(read_only=True)

    class Meta:
        model = Compatibilite
        fields = ["id", "type_investissement", "type_consommable"]


class TypeInvestissementCompatibiliteWriteSerializer(serializers.Serializer):
    """Liste des consommables compatibles à enregistrer pour un type."""

    type_consommable_ids = IdListField(queryset=TypeConsommable.objects.all())


class InvestissementDetailSerializer(serializers.ModelSerializer):
    """Équipement complet, en lecture."""

    type_investissement = TypeInvestissementSummarySerializer(read_only=True)
    departement_actuel = DepartementSummarySerializer(read_only=True)
    statut_display = serializers.CharField(
        source="get_statut_display", read_only=True
    )

    class Meta:
        model = Investissement
        fields = [
            "id",
            "type_investissement",
            "departement_actuel",
            "code_inventaire",
            "numero_serie",
            "date_acquisition",
            "statut",
            "statut_display",
            "compteur_actuel",
            "adresse_ip",
            "snmp_actif",
            "snmp_port",
            "snmp_version",
            "snmp_oid_compteur",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class InvestissementSummarySerializer(serializers.ModelSerializer):
    """Équipement, version courte pour les listes."""

    type_investissement = TypeInvestissementSummarySerializer(read_only=True)

    class Meta:
        model = Investissement
        fields = [
            "id",
            "code_inventaire",
            "numero_serie",
            "statut",
            "compteur_actuel",
            "type_investissement",
            "snmp_actif",
        ]


class InvestissementCreateUpdateSerializer(serializers.ModelSerializer):
    """Saisie d'un équipement (création ou modification)."""

    type_investissement_id = serializers.PrimaryKeyRelatedField(
        source="type_investissement",
        queryset=TypeInvestissement.objects.all(),
    )
    departement_actuel_id = serializers.PrimaryKeyRelatedField(
        source="departement_actuel",
        queryset=Departement.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Investissement
        fields = [
            "id",
            "type_investissement_id",
            "departement_actuel_id",
            "code_inventaire",
            "numero_serie",
            "date_acquisition",
            "compteur_actuel",
        ]
        read_only_fields = ["id"]
        extra_kwargs = {
            "code_inventaire": {"required": False, "allow_blank": True},
        }

    def validate_compteur_actuel(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError(
                "Le compteur actuel doit être positif ou nul."
            )
        return value


class CodeInventaireSerializer(serializers.Serializer):
    """Réponse contenant un ou plusieurs codes d'inventaire proposés."""

    code_inventaire = serializers.CharField()
    codes = serializers.ListField(
        child=serializers.CharField(), required=False
    )


class InvestissementChangeStatutSerializer(serializers.Serializer):
    """Demande de changement de statut d'un équipement."""

    statut = serializers.ChoiceField(choices=Investissement.Statut.choices)
    observation = serializers.CharField(
        max_length=500, required=False, allow_blank=True
    )


class HistoriqueStatutSerializer(serializers.ModelSerializer):
    """Changement de statut d'un équipement, en lecture."""

    ancien_statut_display = serializers.CharField(
        source="get_ancien_statut_display", read_only=True
    )
    nouveau_statut_display = serializers.CharField(
        source="get_nouveau_statut_display", read_only=True
    )
    employe = EmployeSummarySerializer(read_only=True)

    class Meta:
        model = HistoriqueStatutInvestissement
        fields = [
            "id",
            "ancien_statut",
            "ancien_statut_display",
            "nouveau_statut",
            "nouveau_statut_display",
            "employe",
            "observation",
            "date_changement",
        ]


class ConsommableDetailSerializer(serializers.ModelSerializer):
    """Consommable complet, en lecture."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)
    statut_display = serializers.CharField(
        source="get_statut_display", read_only=True
    )

    class Meta:
        model = Consommable
        fields = [
            "id",
            "type_consommable",
            "code_barre_lot",
            "statut",
            "statut_display",
            "usage_declare",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ConsommableSummarySerializer(serializers.ModelSerializer):
    """Consommable, version courte pour les listes."""

    type_consommable = TypeConsommableSummarySerializer(read_only=True)

    class Meta:
        model = Consommable
        fields = [
            "id",
            "code_barre_lot",
            "statut",
            "usage_declare",
            "type_consommable",
        ]


class ConsommableCreateUpdateSerializer(serializers.ModelSerializer):
    """Saisie d'un consommable (création ou modification)."""

    type_consommable_id = serializers.PrimaryKeyRelatedField(
        source="type_consommable",
        queryset=TypeConsommable.objects.all(),
    )

    class Meta:
        model = Consommable
        fields = [
            "id",
            "type_consommable_id",
            "code_barre_lot",
            "usage_declare",
        ]
        read_only_fields = ["id"]

    def validate_usage_declare(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError(
                "L'usage déclaré doit être positif ou nul."
            )
        return value


class ConsommableChangeStatutSerializer(serializers.Serializer):
    """Demande de changement de statut d'un consommable."""

    statut = serializers.ChoiceField(choices=Consommable.Statut.choices)
